"""Builds ``UsageReport`` documents from aggregates and runs the output content guard."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, time, timedelta
from typing import Any, Final

from neurosphere_contracts.estate.v1.usage_report import UsageReport

from neurosphere_connector_m365_copilot.guard import assert_aggregate_only
from neurosphere_connector_m365_copilot.usage import UsageSnapshot

__all__ = ["audit_report", "stamp", "usage_report"]

_SOURCE: Final = "m365_copilot"


def stamp(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _metric(name: str, value: float | None, feature: str | None = None) -> dict[str, Any]:
    return {
        "metric": name,
        "feature": feature,
        "value": None if value is None else float(value),
        "unit": "count",
        "currency": None,
        "suppressed_below": None,
    }


def _build(
    *,
    report_id: str,
    connector_id: str,
    domain_id: str,
    start: datetime,
    end: datetime,
    now: datetime,
    metrics: Sequence[Mapping[str, Any]],
) -> UsageReport:
    cloud, customer = domain_id.split(":", 2)[:2]
    document = {
        "schema_version": "1.0.0",
        "report_id": report_id,
        "cloud": cloud,
        "customer_id": customer,
        "domain_id": domain_id,
        "source_system": _SOURCE,
        "connector_id": connector_id,
        "period_start": stamp(start),
        "period_end": stamp(end),
        "granularity": "period_total",
        "metrics": list(metrics),
        # The schema's meaning: the vendor can report per-user figures. Only counts are stored.
        "per_user_available": True,
        "collected_at": stamp(now),
    }
    assert_aggregate_only(document)
    return UsageReport.model_validate(document)


def usage_report(
    snapshot: UsageSnapshot, *, connector_id: str, domain_id: str, now: datetime
) -> UsageReport:
    end = datetime.combine(snapshot.refresh, time.max.replace(microsecond=0), tzinfo=UTC)
    start = datetime.combine(snapshot.refresh, time.min, tzinfo=UTC) - timedelta(
        days=snapshot.period_days
    )
    metrics = [
        # The page lists enabled users but not that the row count is the seat count: unknown.
        _metric("seats_assigned", None),
        _metric("active_users", snapshot.active_users),
        *(_metric("active_users", n, tok) for tok, n in sorted(snapshot.per_app.items())),
        _metric("interactions", snapshot.interactions),
    ]
    return _build(
        report_id=f"m365-usage-d{snapshot.period_days}-{snapshot.refresh:%Y%m%d}",
        connector_id=connector_id,
        domain_id=domain_id,
        start=start,
        end=end,
        now=now,
        metrics=metrics,
    )


def audit_report(
    *,
    start: datetime,
    end: datetime,
    interactions: Mapping[str, int],
    agent_interactions: int,
    distinct_users: int,
    connector_id: str,
    domain_id: str,
    now: datetime,
) -> UsageReport:
    metrics = [
        _metric("interactions", sum(interactions.values())),
        *(_metric("interactions", n, f"app-{host}") for host, n in sorted(interactions.items())),
        _metric("interactions", agent_interactions, "agents"),
        _metric("active_users", distinct_users),
    ]
    return _build(
        report_id=f"m365-audit-{start:%Y%m%d}t{start:%H%M}-{end:%Y%m%d}t{end:%H%M}",
        connector_id=connector_id,
        domain_id=domain_id,
        start=start,
        end=end,
        now=now,
        metrics=metrics,
    )
