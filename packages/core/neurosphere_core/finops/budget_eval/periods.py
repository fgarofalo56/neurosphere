"""Calendar UTC budget periods (PRP-115 clarification 3): month, quarter, year; no fiscal offset."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Final

from neurosphere_core.ledger.totals import TimeWindow

__all__ = ["PERIODS", "period_window"]

PERIODS: Final = ("monthly", "quarterly", "annual")


def period_window(period: str, now: datetime) -> TimeWindow:
    """Half-open window of the calendar period that contains ``now`` (UTC)."""
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    moment = now.astimezone(UTC)
    if period == "monthly":
        start_month, span = moment.month, 1
    elif period == "quarterly":
        start_month, span = 3 * ((moment.month - 1) // 3) + 1, 3
    elif period == "annual":
        start_month, span = 1, 12
    else:
        raise ValueError(f"unknown budget period: {period}")
    start = datetime(moment.year, start_month, 1, tzinfo=UTC)
    end_index = start_month - 1 + span
    end = datetime(moment.year + end_index // 12, end_index % 12 + 1, 1, tzinfo=UTC)
    return TimeWindow(start, end)
