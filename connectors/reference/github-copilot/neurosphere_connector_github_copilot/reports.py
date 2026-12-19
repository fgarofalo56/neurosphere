"""Builds ``UsageReport`` documents from aggregates and runs the output content guard."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime, time
from typing import Any, Final

from neurosphere_contracts.estate.v1.usage_report import UsageReport

from neurosphere_connector_github_copilot.guard import assert_aggregate_only
from neurosphere_connector_github_copilot.models import DayRecord
from neurosphere_connector_github_copilot.seats import SeatResult

__all__ = ["day_report", "seats_report", "stamp"]

_SOURCE: Final = "github_copilot"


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
    granularity: str,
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
        "granularity": granularity,
        "metrics": list(metrics),
        # Per-user reports exist but are never ingested: aggregates only.
        "per_user_available": False,
        "collected_at": stamp(now),
    }
    assert_aggregate_only(document)
    return UsageReport.model_validate(document)


def seats_report(
    seats: SeatResult, *, connector_id: str, domain_id: str, now: datetime
) -> UsageReport:
    metrics = [
        _metric("seats_assigned", seats.seats),
        *(
            _metric("seats_assigned", n, f"plan-{plan}")
            for plan, n in sorted(seats.by_plan.items())
        ),
        _metric("seats_assigned", seats.pending_cancellation, "pending-cancellation"),
        # A lower bound: last_activity_at only reflects IDEs with telemetry enabled.
        _metric("seats_active", seats.active, "last-activity-28d"),
    ]
    return _build(
        report_id=f"ghcopilot-seats-{connector_id}-{now:%Y%m%d}",
        granularity="period_total",
        connector_id=connector_id,
        domain_id=domain_id,
        start=now,
        end=now,
        now=now,
        metrics=metrics,
    )


def day_report(
    day: date, record: DayRecord, *, connector_id: str, domain_id: str, now: datetime
) -> UsageReport:
    metrics = [
        _metric("active_users", record.daily_active_users, "daily"),
        _metric("active_users", record.weekly_active_users, "weekly"),
        _metric("active_users", record.monthly_active_users, "monthly"),
        _metric("interactions", record.user_initiated_interaction_count),
        _metric("interactions", record.code_generation_activity_count, "code-generation"),
        _metric("interactions", record.code_acceptance_activity_count, "code-acceptance"),
    ]
    return _build(
        report_id=f"ghcopilot-usage-{connector_id}-{day:%Y%m%d}",
        granularity="day",
        connector_id=connector_id,
        domain_id=domain_id,
        start=datetime.combine(day, time.min, tzinfo=UTC),
        end=datetime.combine(day, time.max.replace(microsecond=0), tzinfo=UTC),
        now=now,
        metrics=metrics,
    )
