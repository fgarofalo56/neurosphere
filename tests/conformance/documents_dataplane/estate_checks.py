"""Checks every set of estate stores must pass. ``world`` is ``(leases, statuses, usage)``."""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from neurosphere_contracts.estate.v1.usage_report import UsageReport
from neurosphere_core.admin.estate.models import ConnectorStatus
from neurosphere_core.admin.estate.repository import LeaseLostError

T0 = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
TTL = timedelta(seconds=120)


def _customer() -> str:
    return f"c{uuid.uuid4().hex[:12]}"


def at(seconds: int) -> datetime:
    return T0 + timedelta(seconds=seconds)


def status(customer: str, config_id: str = "cfg-a", **overrides: Any) -> ConnectorStatus:
    values: dict[str, Any] = {
        "customer_id": customer,
        "cloud": "commercial",
        "config_id": config_id,
        "connector_kind": "m365_copilot",
        "display_name": "M365 Copilot",
        "state": "healthy",
        "verification_file": "docs/connectors/verification/m365-copilot.md",
        "updated_at": T0,
    }
    values.update(overrides)
    return ConnectorStatus(**values)


def report(customer: str, report_id: str = "r-1", collected: str = "2026-12-02T01:00:00Z") -> Any:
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


async def _take(leases: Any, customer: str, holder: str = "A", seconds: int = 0) -> Any:
    lease = await leases.acquire(customer, "cfg-a", holder, now=at(seconds), ttl=TTL)
    assert lease is not None
    return lease


async def check_two_racing_acquirers_one_winner(world: Any) -> None:
    leases, _, _ = world
    customer = _customer()
    results = await asyncio.gather(
        *(leases.acquire(customer, "cfg-a", h, now=T0, ttl=TTL) for h in "ABCD")
    )
    assert sum(r is not None for r in results) == 1


async def check_lease_expiry_takeover_renew_and_release(world: Any) -> None:
    leases, _, _ = world
    customer = _customer()
    first = await _take(leases, customer)
    done1 = await leases.acquire(customer, "cfg-a", "B", now=at(10), ttl=TTL)
    assert done1 is None
    renewed = await leases.renew(first, now=at(60), ttl=TTL)
    assert renewed.etag != first.etag
    assert await leases.holds(first, now=at(61))  # the same acquisition
    second = await _take(leases, customer, "B", 500)
    with pytest.raises(LeaseLostError):
        await leases.renew(renewed, now=at(501), ttl=TTL)
    await leases.release(renewed, now=at(502))  # lost: ignored
    assert await leases.holds(second, now=at(503))
    await leases.release(second, now=at(504))
    done2 = await leases.acquire(customer, "cfg-a", "C", now=at(505), ttl=TTL)
    assert done2 is not None
    done3 = await leases.acquire(_customer(), "cfg-a", "Z", now=at(505), ttl=TTL)
    assert done3 is not None


async def check_a_stale_writer_is_fenced(world: Any) -> None:
    leases, statuses, usage = world
    customer = _customer()
    first = await _take(leases, customer)
    await statuses.save(status(customer), lease=first, now=T0)
    done4 = await usage.put(report(customer), lease=first, now=T0)
    assert done4
    second = await _take(leases, customer, "B", 500)
    with pytest.raises(LeaseLostError):
        await statuses.save(status(customer, state="failing"), lease=first, now=at(501))
    with pytest.raises(LeaseLostError):
        await usage.put(report(customer, "r-2"), lease=first, now=at(501))
    assert (await statuses.get(customer, "cfg-a")).state == "healthy"
    assert await usage.get(customer, "r-2") is None
    await statuses.save(status(customer), lease=second, now=at(501))
    other = status(_customer())
    with pytest.raises(LeaseLostError):
        await statuses.save(other, lease=second, now=at(501))


async def check_static_status_writes_only_a_change(world: Any) -> None:
    _, statuses, _ = world
    customer = _customer()
    done5 = await statuses.save_static(status(customer))
    assert done5 is True
    done6 = await statuses.save_static(status(customer, updated_at=at(9)))
    assert done6 is False
    done7 = await statuses.save_static(status(customer, display_name="x"))
    assert done7 is True


async def check_lists_are_sorted_bounded_and_per_customer(world: Any) -> None:
    leases, statuses, usage = world
    one, two = _customer(), _customer()
    lease = await _take(leases, one)
    for config in ("cfg-c", "cfg-a", "cfg-b"):
        await statuses.save_static(status(one, config))
    for report_id in ("r-2", "r-1"):
        await usage.put(report(one, report_id), lease=lease, now=T0)
    assert [s.config_id for s in await statuses.list(one)] == ["cfg-a", "cfg-b", "cfg-c"]
    assert [s.config_id for s in await statuses.list(one, limit=2)] == ["cfg-a", "cfg-b"]
    assert [r.report_id.root for r in await usage.list(one)] == ["r-1", "r-2"]
    assert await statuses.list(two) == [] and await usage.list(two) == []
    assert await statuses.get(two, "cfg-a") is None and await usage.get(two, "r-1") is None
    with pytest.raises(ValueError, match="limit"):
        await usage.list(one, limit=0)


async def check_usage_filters_apply_before_the_limit(world: Any) -> None:
    leases, _, usage = world
    customer = _customer()
    lease = await _take(leases, customer)
    for report_id in ("a-1", "a-2", "b-1", "b-2", "c-1"):
        stored = await usage.put(report(customer, report_id), lease=lease, now=T0)
        assert stored
    found = await usage.list(customer, limit=2, report_id_prefix="b-")
    assert [r.report_id.root for r in found] == ["b-1", "b-2"]
    assert await usage.list(customer, report_id_prefix="d") == []
    since = datetime(2026, 12, 1, tzinfo=UTC)
    assert len(await usage.list(customer, period_from=since)) == 5
    assert await usage.list(customer, period_from=since + timedelta(seconds=1)) == []


async def check_an_older_report_never_replaces_a_newer_one(world: Any) -> None:
    leases, _, usage = world
    customer = _customer()
    lease = await _take(leases, customer)
    newer = report(customer, collected="2026-12-03T00:00:00Z")
    done8 = await usage.put(newer, lease=lease, now=T0)
    assert done8
    done9 = await usage.put(report(customer), lease=lease, now=T0)
    assert done9 is False
    done10 = await usage.put(newer, lease=lease, now=T0)
    assert done10 is True
    assert await usage.get(customer, "r-1") == newer


async def check_concurrent_reports_end_with_the_newest(world: Any) -> None:
    leases, _, usage = world
    customer = _customer()
    lease = await _take(leases, customer)
    stamps = [f"2026-12-0{n}T00:00:00Z" for n in (3, 5, 4)]
    await asyncio.gather(
        *(usage.put(report(customer, collected=s), lease=lease, now=T0) for s in stamps)
    )
    assert await usage.get(customer, "r-1") == report(customer, collected=max(stamps))


CHECKS = {
    name.removeprefix("check_"): check
    for name, check in list(globals().items())
    if name.startswith("check_")
}
