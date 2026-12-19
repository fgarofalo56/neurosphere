"""Builds the per-application, per-day ``UsageReport`` and runs the output guard.

The guard re-checks the dumped document: every key must be a schema key and no string may look
like an email, a UPN, a URL, a GUID outside an ``app-`` feature, or a long value. A report that
fails is dropped, never sent (layer two behind the parse-time allowlist in ``models.py``).
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime, time, timedelta
from typing import Any, Final

from neurosphere_contracts.estate.v1.usage_report import UsageReport
from neurosphere_core.detections.shadow_ai.codec import SOURCE_SYSTEM, app_id_of, report_id

__all__ = ["REPORT_KEYS", "OutputGuardError", "assert_aggregate_only", "day_report", "stamp"]

REPORT_KEYS: Final = frozenset(
    {
        "schema_version", "report_id", "cloud", "customer_id", "domain_id", "source_system",
        "connector_id", "period_start", "period_end", "granularity", "metrics",
        "per_user_available", "collected_at", "metric", "feature", "value", "unit", "currency",
        "suppressed_below",
    }
)  # fmt: skip
_EMAIL_OR_URL: Final = re.compile(r"@|://")
_GUID: Final = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-")


class OutputGuardError(Exception):
    """An output holds an unknown key or a person-shaped string. Fixed message."""

    def __init__(self) -> None:
        super().__init__("output rejected by the guard")


def _walk(node: Any, *, key: str | None = None) -> None:
    if isinstance(node, Mapping):
        for k, value in node.items():  # pyright: ignore[reportUnknownVariableType]
            if k not in REPORT_KEYS:
                raise OutputGuardError
            _walk(value, key=str(k))  # pyright: ignore[reportUnknownArgumentType]
    elif isinstance(node, list):
        for item in node:  # pyright: ignore[reportUnknownVariableType]
            _walk(item)
    elif isinstance(node, str):
        if len(node) > 256 or _EMAIL_OR_URL.search(node):
            raise OutputGuardError
        if key == "feature":
            if app_id_of(node) is None:
                raise OutputGuardError
        elif _GUID.search(node):
            raise OutputGuardError


def assert_aggregate_only(document: Mapping[str, Any]) -> None:
    _walk(document)


def stamp(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def day_report(
    *,
    app_key: str,
    day: date,
    metrics: Sequence[Mapping[str, Any]],
    connector_id: str,
    domain_id: str,
    now: datetime,
) -> UsageReport:
    cloud, customer = domain_id.split(":", 2)[:2]
    start = datetime.combine(day, time.min, tzinfo=UTC)
    document = {
        "schema_version": "1.0.0",
        "report_id": report_id(app_key, day),
        "cloud": cloud,
        "customer_id": customer,
        "domain_id": domain_id,
        "source_system": SOURCE_SYSTEM,
        "connector_id": connector_id,
        "period_start": stamp(start),
        "period_end": stamp(start + timedelta(days=1) - timedelta(seconds=1)),
        "granularity": "day",
        "metrics": list(metrics),
        # Graph returns per-user sign-ins, but only aggregates are stored (clarification 7 says
        # per_user_available=false for this source: the product never offers per-user detail).
        "per_user_available": False,
        "collected_at": stamp(now),
    }
    assert_aggregate_only(document)
    return UsageReport.model_validate(document)
