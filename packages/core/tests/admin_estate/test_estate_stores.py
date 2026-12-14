"""In-memory estate stores: status model, lease fence, usage reports (PRP-117 item 2)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from neurosphere_contracts.estate.v1.usage_report import UsageReport
from neurosphere_core.admin.estate import (
    ConnectorStatus,
    InMemoryConnectorLeaseStore,
    InMemoryConnectorStatusRepository,
    InMemoryUsageReportRepository,
    LeaseLostError,
)
from pydantic import ValidationError

T0 = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
TTL = timedelta(seconds=120)


def _status(config_id: str = "cfg-a", customer: str = "acme", **kw: Any) -> ConnectorStatus:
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


def _report(customer: str = "acme", report_id: str = "r-1") -> UsageReport:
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
            "collected_at": "2026-12-02T01:00:00Z",
        }
    )


def test_status_unknown_is_none_and_reason_is_a_code() -> None:
    status = _status()
    assert status.coverage_expected is None
    assert status.freshness_lag_ms is None
    with pytest.raises(ValidationError):
        _status(reason="Connection failed: https://u:p@x.test")
    with pytest.raises(ValidationError):
        _status(state="exploded")
    with pytest.raises(ValidationError):
        _status(freshness_lag_ms=-1)


async def test_lease_exclusive_until_expiry_then_taken_over() -> None:
    leases = InMemoryConnectorLeaseStore()
    a = await leases.acquire("acme", "cfg-a", "A", now=T0, ttl=TTL)
    assert a is not None
    assert (
        await leases.acquire("acme", "cfg-a", "B", now=T0 + timedelta(seconds=10), ttl=TTL) is None
    )
    later = T0 + TTL + timedelta(seconds=1)
    b = await leases.acquire("acme", "cfg-a", "B", now=later, ttl=TTL)
    assert b is not None
    assert not await leases.holds(a, now=later)
    with pytest.raises(LeaseLostError):
        await leases.renew(a, now=later, ttl=TTL)
    renewed = await leases.renew(b, now=later + timedelta(seconds=5), ttl=TTL)
    assert renewed.etag != b.etag


async def test_other_customer_lease_is_independent() -> None:
    leases = InMemoryConnectorLeaseStore()
    assert await leases.acquire("acme", "cfg-a", "A", now=T0, ttl=TTL) is not None
    assert await leases.acquire("other", "cfg-a", "B", now=T0, ttl=TTL) is not None


async def test_fenced_status_and_usage_refuse_a_lost_lease() -> None:
    leases = InMemoryConnectorLeaseStore()
    statuses = InMemoryConnectorStatusRepository(leases)
    usage = InMemoryUsageReportRepository(leases)
    a = await leases.acquire("acme", "cfg-a", "A", now=T0, ttl=TTL)
    assert a is not None
    await statuses.save(_status(), lease=a, now=T0)
    await usage.put(_report(), lease=a, now=T0)
    later = T0 + TTL + timedelta(seconds=1)
    assert await leases.acquire("acme", "cfg-a", "B", now=later, ttl=TTL) is not None
    with pytest.raises(LeaseLostError):
        await statuses.save(_status(state="failing"), lease=a, now=later)
    with pytest.raises(LeaseLostError):
        await usage.put(_report(report_id="r-2"), lease=a, now=later)
    stored = await statuses.get("acme", "cfg-a")
    assert stored is not None and stored.state == "healthy"
    assert await usage.get("acme", "r-2") is None


async def test_fence_refuses_a_lease_of_another_config() -> None:
    leases = InMemoryConnectorLeaseStore()
    statuses = InMemoryConnectorStatusRepository(leases)
    a = await leases.acquire("acme", "cfg-a", "A", now=T0, ttl=TTL)
    assert a is not None
    with pytest.raises(LeaseLostError):
        await statuses.save(_status(config_id="cfg-b"), lease=a, now=T0)


async def test_reads_are_per_customer_bounded_and_sorted() -> None:
    leases = InMemoryConnectorLeaseStore()
    statuses = InMemoryConnectorStatusRepository(leases)
    for cid in ("cfg-b", "cfg-a", "cfg-c"):
        await statuses.save_static(_status(config_id=cid, state="not_built"))
    await statuses.save_static(_status(config_id="cfg-x", customer="other"))
    rows = await statuses.list("acme", limit=2)
    assert [r.config_id for r in rows] == ["cfg-a", "cfg-b"]
    assert await statuses.get("other", "cfg-a") is None
    with pytest.raises(ValueError):
        await statuses.list("acme", limit=0)


async def test_save_static_skips_an_unchanged_document() -> None:
    statuses = InMemoryConnectorStatusRepository(InMemoryConnectorLeaseStore())
    assert await statuses.save_static(_status(state="not_built")) is True
    assert (
        await statuses.save_static(_status(state="not_built", updated_at=T0 + timedelta(hours=1)))
        is False
    )
    assert await statuses.save_static(_status(state="idle")) is True


async def test_release_expires_the_lease_for_the_next_holder() -> None:
    leases = InMemoryConnectorLeaseStore()
    a = await leases.acquire("acme", "cfg-a", "A", now=T0, ttl=TTL)
    assert a is not None
    await leases.release(a, now=T0 + timedelta(seconds=1))
    assert await leases.acquire("acme", "cfg-a", "B", now=T0 + timedelta(seconds=2), ttl=TTL)


async def test_usage_put_is_monotonic_on_collected_at() -> None:
    leases = InMemoryConnectorLeaseStore()
    usage = InMemoryUsageReportRepository(leases)
    lease = await leases.acquire("acme", "cfg-a", "A", now=T0, ttl=TTL)
    assert lease is not None
    newer = _report().model_copy(
        update={
            "collected_at": _report().collected_at.model_copy(
                update={"root": "2026-12-03T01:00:00Z"}
            )
        }
    )
    assert await usage.put(_report(), lease=lease, now=T0) is True
    assert await usage.put(newer, lease=lease, now=T0) is True
    # an older report is ignored (False), never an error, and never replaces the newer one
    assert await usage.put(_report(), lease=lease, now=T0) is False
    stored = await usage.get("acme", "r-1")
    assert stored is not None and stored.collected_at.root == "2026-12-03T01:00:00Z"
    # an equal report replaces (idempotent re-put)
    assert await usage.put(newer, lease=lease, now=T0) is True
