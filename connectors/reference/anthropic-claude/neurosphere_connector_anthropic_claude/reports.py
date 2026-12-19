"""Builds ``UsageReport`` documents from aggregates and runs the output content guard."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any, Final, Literal

from neurosphere_contracts.estate.v1.usage_report import UsageReport

from neurosphere_connector_anthropic_claude.guard import assert_aggregate_only

__all__ = [
    "MAX_METRICS",
    "Metric",
    "day_bounds",
    "day_reports",
    "feature_of",
    "stamp",
]

MAX_METRICS: Final = 64
_FEATURE: Final = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
Unit = Literal["count", "currency", "tokens"]


@dataclass(frozen=True, slots=True)
class Metric:
    metric: str
    value: float | None
    unit: Unit = "count"
    feature: str | None = None

    def document(self) -> dict[str, Any]:
        currency = "USD" if self.unit == "currency" and self.value is not None else None
        return {
            "metric": self.metric,
            "feature": self.feature,
            "value": None if self.value is None else float(self.value),
            "unit": self.unit,
            "currency": currency,
            "suppressed_below": None,
        }


def stamp(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def feature_of(raw: str | None, *, prefix: str = "", fallback: str = "other") -> str:
    """A lowercase feature token for a vendor label; ``fallback`` when it does not fit one."""
    token = f"{prefix}{(raw or '').strip().lower()}"
    if raw and _FEATURE.fullmatch(token):
        return token
    return f"{prefix}{fallback}"


def day_bounds(day: date) -> tuple[datetime, datetime]:
    start = datetime.combine(day, time.min, tzinfo=UTC)
    return start, start + timedelta(days=1)


def _report_id(signal: str, day: date, connector_id: str, part: int) -> str:
    digest = hashlib.sha256(connector_id.encode("utf-8")).hexdigest()[:12]
    return f"anthropic-{signal}-{day:%Y%m%d}-{digest}-p{part}"


def day_reports(
    *,
    signal: str,
    source_system: Literal["anthropic_claude", "claude_code"],
    day: date,
    metrics: Sequence[Metric],
    connector_id: str,
    domain_id: str,
    now: datetime,
    per_user_available: bool,
) -> list[UsageReport]:
    """One report per 64 metrics for one UTC day (an empty list for no metrics). Each document is
    checked by the content guard before it is validated; a guard failure raises."""
    cloud, customer = domain_id.split(":", 2)[:2]
    start, end = day_bounds(day)
    docs = [m.document() for m in metrics]
    out: list[UsageReport] = []
    for part, offset in enumerate(range(0, len(docs), MAX_METRICS), start=1):
        document = {
            "schema_version": "1.0.0",
            "report_id": _report_id(signal, day, connector_id, part),
            "cloud": cloud,
            "customer_id": customer,
            "domain_id": domain_id,
            "source_system": source_system,
            "connector_id": connector_id,
            "period_start": stamp(start),
            "period_end": stamp(end),
            "granularity": "day",
            "metrics": docs[offset : offset + MAX_METRICS],
            # The vendor may report per user (Claude Code); aggregates only are ever emitted.
            "per_user_available": per_user_available,
            "collected_at": stamp(now),
        }
        assert_aggregate_only(document)
        out.append(UsageReport.model_validate(document))
    return out
