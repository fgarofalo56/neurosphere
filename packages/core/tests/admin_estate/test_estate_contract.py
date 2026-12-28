"""One contract, two implementations: the in-memory twins and the Cosmos classes (PRP-117 item 4).

Every test runs against both. The Cosmos classes run over the in-process fake container
(``EstateFakeContainer``); the emulator run is ``tests/integration/estate/test_estate_emulator.py``.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from neurosphere_contracts.estate.v1.usage_report import UsageReport
from neurosphere_core.admin.estate import (
    ConnectorLeaseStore,
    ConnectorStatus,
    ConnectorStatusRepository,
    InMemoryConnectorLeaseStore,
    InMemoryConnectorStatusRepository,
    InMemoryUsageReportRepository,
    LeaseLostError,
    UsageReportRepository,
)
from neurosphere_core.admin.estate.cosmos import (
    CosmosConnectorStatusRepository,
    CosmosUsageReportRepository,
)

from .estate_fake_container import EstateFakeContainer

T0 = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
TTL = timedelta(seconds=120)


@dataclass
class World:
    """One backing store and a factory for a second replica's view of the same data."""

    leases: ConnectorLeaseStore
    statuses: ConnectorStatusRepository
    usage: UsageReportRepository


def _memory() -> World:
    leases = InMemoryConnectorLeaseStore()
    statuses = InMemoryConnectorStatusRepository(leases)
    return World(leases, statuses, InMemoryUsageReportRepository(leases))


def _cosmos() -> World:
    statuses = CosmosConnectorStatusRepository(EstateFakeContainer())  # type: ignore[arg-type]
    usage = CosmosUsageReportRepository(EstateFakeContainer(), statuses.leases)  # type: ignore[arg-type]
    return World(statuses.leases, statuses, usage)


@pytest.fixture(params=["memory", "cosmos"])
def world(request: pytest.FixtureRequest) -> World:
    return _memory() if request.param == "memory" else _cosmos()


def status(config_id: str = "cfg-a", customer: str = "acme", **kw: Any) -> ConnectorStatus:
    base: dict[str, Any] = {
        "customer_id": customer,
        "cloud": "commercial",
        "config_id": config_id,
        "connector_kind": "m365_copilot",
        "display_name": "M365 Copilot",
        "state": "healthy",
        "verification_file": "docs/connectors/verification/m365-copilot.md",
        "updated_at": T0,
    }
    base.update(kw)
    return ConnectorStatus(**base)


def report(
    customer: str = "acme", report_id: str = "r-1", collected: str = "2026-12-02T01:00:00Z"
) -> UsageReport:
    return UsageReport.model_validate(
        {
            "schema_version": "1.0.0",
            "report_id": report_id,
            "cloud": "commercial",
            "customer_id": customer,
            "domain_id": f"commercial:{customer}:neurosphere:domain:d1",
            "source_system": "cursor",
            "connector_id": "cfg-a",
            "period_start": "2026-12-01T00:00:00Z",
            "period_end": "2026-12-02T00:00:00Z",
            "granularity": "day",
            "metrics": [],
            "per_user_available": False,
            "collected_at": collected,
        }
    )


async def take(world: World, holder: str = "A", config: str = "cfg-a", at: datetime = T0) -> Any:
    lease = await world.leases.acquire("acme", config, holder, now=at, ttl=TTL)
    assert lease is not None
    return lease


async def test_lease_is_exclusive_until_expiry_then_taken_over(world: World) -> None:
    a = await take(world)
    early = T0 + timedelta(seconds=10)
    assert await world.leases.acquire("acme", "cfg-a", "B", now=early, ttl=TTL) is None
    later = T0 + TTL + timedelta(seconds=1)
    b = await world.leases.acquire("acme", "cfg-a", "B", now=later, ttl=TTL)
    assert b is not None
    assert not await world.leases.holds(a, now=later)
    with pytest.raises(LeaseLostError):
        await world.leases.renew(a, now=later, ttl=TTL)
    assert await world.leases.holds(b, now=later)


async def test_two_racing_acquirers_one_winner(world: World) -> None:
    results = await asyncio.gather(
        world.leases.acquire("acme", "cfg-a", "A", now=T0, ttl=TTL),
        world.leases.acquire("acme", "cfg-a", "B", now=T0, ttl=TTL),
    )
    assert sorted(r.holder for r in results if r is not None) in (["A"], ["B"])


async def test_leases_are_per_customer_and_per_config(world: World) -> None:
    await take(world)
    assert await world.leases.acquire("other", "cfg-a", "B", now=T0, ttl=TTL) is not None
    assert await world.leases.acquire("acme", "cfg-b", "B", now=T0, ttl=TTL) is not None


async def test_renew_extends_and_changes_the_etag(world: World) -> None:
    a = await take(world)
    renewed = await world.leases.renew(a, now=T0 + timedelta(seconds=60), ttl=TTL)
    assert renewed.etag != a.etag
    assert renewed.expires_at == T0 + timedelta(seconds=60) + TTL
    assert await world.leases.holds(renewed, now=T0 + TTL + timedelta(seconds=30))


async def test_status_save_then_renew_release_and_save_keep_working(world: World) -> None:
    """The lease sequence of one run: every step uses the lease the previous step returned."""
    lease = await take(world)
    at = T0 + timedelta(seconds=10)
    await world.statuses.save(status(), lease=lease, now=at)
    # The save fenced the write by rewriting the lease document; the holder's lease still works.
    assert await world.leases.holds(lease, now=at)
    lease = await world.leases.renew(lease, now=at, ttl=TTL)
    await world.statuses.save(status(state="degraded", reason="partial"), lease=lease, now=at)
    lease = await world.leases.renew(lease, now=at + timedelta(seconds=1), ttl=TTL)
    stored = await world.statuses.get("acme", "cfg-a")
    assert stored is not None and stored.state == "degraded"
    await world.leases.release(lease, now=at + timedelta(seconds=2))
    assert not await world.leases.holds(lease, now=at + timedelta(seconds=3))
    with pytest.raises(LeaseLostError):
        await world.statuses.save(status(), lease=lease, now=at + timedelta(seconds=3))
    # release expires the document and keeps it: the next replica takes over at once
    assert await world.leases.acquire("acme", "cfg-a", "B", now=at + timedelta(seconds=3), ttl=TTL)


async def test_an_older_lease_object_of_the_same_acquisition_still_writes(world: World) -> None:
    """A renewal that lands while a save is in flight must not fail that save."""
    old = await take(world)
    await world.leases.renew(old, now=T0 + timedelta(seconds=5), ttl=TTL)
    await world.statuses.save(status(), lease=old, now=T0 + timedelta(seconds=6))
    assert await world.statuses.get("acme", "cfg-a") is not None


async def test_fenced_status_and_usage_refuse_a_stale_writer(world: World) -> None:
    a = await take(world)
    await world.statuses.save(status(), lease=a, now=T0)
    await world.usage.put(report(), lease=a, now=T0)
    later = T0 + TTL + timedelta(seconds=1)
    assert await world.leases.acquire("acme", "cfg-a", "B", now=later, ttl=TTL) is not None
    with pytest.raises(LeaseLostError):
        await world.statuses.save(status(state="failing"), lease=a, now=later)
    with pytest.raises(LeaseLostError):
        await world.usage.put(report(report_id="r-2"), lease=a, now=later)
    stored = await world.statuses.get("acme", "cfg-a")
    assert stored is not None and stored.state == "healthy"
    assert await world.usage.get("acme", "r-2") is None


async def test_a_reacquire_by_the_same_holder_invalidates_the_old_lease(world: World) -> None:
    first = await take(world)
    second = await take(world, at=T0 + timedelta(seconds=1))
    assert second.etag != first.etag
    with pytest.raises(LeaseLostError):
        await world.statuses.save(status(), lease=first, now=T0 + timedelta(seconds=2))
    await world.statuses.save(status(), lease=second, now=T0 + timedelta(seconds=2))


async def test_a_lease_of_another_config_or_customer_cannot_write(world: World) -> None:
    a = await take(world)
    with pytest.raises(LeaseLostError):
        await world.statuses.save(status(config_id="cfg-b"), lease=a, now=T0)
    with pytest.raises(LeaseLostError):
        await world.statuses.save(status(customer="other"), lease=a, now=T0)
    with pytest.raises(LeaseLostError):
        await world.usage.put(report(customer="other"), lease=a, now=T0)


async def test_reads_are_per_customer_bounded_and_sorted(world: World) -> None:
    for cid in ("cfg-b", "cfg-a", "cfg-c"):
        await world.statuses.save_static(status(config_id=cid, state="not_built"))
    await world.statuses.save_static(status(config_id="cfg-x", customer="other"))
    rows = await world.statuses.list("acme", limit=2)
    assert [r.config_id for r in rows] == ["cfg-a", "cfg-b"]
    assert [r.config_id for r in await world.statuses.list("acme")] == ["cfg-a", "cfg-b", "cfg-c"]
    assert await world.statuses.get("other", "cfg-a") is None
    with pytest.raises(ValueError):
        await world.statuses.list("acme", limit=0)


async def test_save_static_skips_an_unchanged_document(world: World) -> None:
    assert await world.statuses.save_static(status(state="not_built")) is True
    assert (
        await world.statuses.save_static(
            status(state="not_built", updated_at=T0 + timedelta(hours=1))
        )
        is False
    )
    assert await world.statuses.save_static(status(state="idle")) is True
    stored = await world.statuses.get("acme", "cfg-a")
    assert stored is not None and stored.state == "idle"


async def test_status_round_trips_unknowns_as_none(world: World) -> None:
    lease = await take(world)
    await world.statuses.save(
        status(coverage_expected=4, coverage_answered=None, freshness_lag_ms=None),
        lease=lease,
        now=T0,
    )
    stored = await world.statuses.get("acme", "cfg-a")
    assert stored is not None
    assert stored.coverage_expected == 4
    assert stored.coverage_answered is None and stored.freshness_lag_ms is None


async def test_usage_put_is_monotonic_on_collected_at(world: World) -> None:
    lease = await take(world)
    assert await world.usage.put(report(), lease=lease, now=T0) is True
    newer = report(collected="2026-12-03T01:00:00Z")
    assert await world.usage.put(newer, lease=lease, now=T0) is True
    assert await world.usage.put(report(), lease=lease, now=T0) is False
    stored = await world.usage.get("acme", "r-1")
    assert stored is not None and stored.collected_at.root == "2026-12-03T01:00:00Z"
    assert await world.usage.put(newer, lease=lease, now=T0) is True


async def test_usage_list_is_per_customer_bounded_and_sorted(world: World) -> None:
    lease = await take(world)
    for rid in ("r-3", "r-1", "r-2"):
        await world.usage.put(report(report_id=rid), lease=lease, now=T0)
    other = await world.leases.acquire("other", "cfg-a", "A", now=T0, ttl=TTL)
    assert other is not None
    await world.usage.put(report(customer="other", report_id="r-0"), lease=other, now=T0)
    assert [r.report_id.root for r in await world.usage.list("acme", limit=2)] == ["r-1", "r-2"]
    assert await world.usage.get("other", "r-1") is None


async def test_usage_list_filters_by_prefix_and_period_before_the_limit(world: World) -> None:
    lease = await take(world, "A")
    for report_id in ("a-1", "esa-app-20261201", "esb-1", "r-1"):
        await world.usage.put(report(report_id=report_id), lease=lease, now=T0)
    found = await world.usage.list("acme", limit=1, report_id_prefix="esa-")
    assert [r.report_id.root for r in found] == ["esa-app-20261201"]
    start = datetime(2026, 12, 1, tzinfo=UTC)
    assert len(await world.usage.list("acme", period_from=start)) == 4
    later = datetime(2026, 12, 2, tzinfo=UTC)
    assert list(await world.usage.list("acme", period_from=later)) == []
