"""Small helpers for sums where a missing vendor figure makes the total unknown, never 0."""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Final

__all__ = ["UNSET", "Sum", "Unset", "add", "known", "parse_instant", "utc_day"]


class Unset:
    """Sentinel: nothing summed yet."""


UNSET: Final = Unset()
Sum = float | None | Unset


def add(current: Sum, value: float | None) -> float | None:
    """``current + value``; None (unknown) as soon as either side is unknown."""
    if isinstance(current, Unset):
        return value
    if current is None or value is None:
        return None
    return current + value


def known(value: Sum) -> float | None:
    """A finished sum: None when unknown or when nothing was summed."""
    return None if isinstance(value, Unset) else value


def parse_instant(raw: str) -> datetime | None:
    """An RFC 3339 timestamp as an aware UTC datetime, or None when unreadable."""
    try:
        moment = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    if moment.tzinfo is None:
        return None
    return moment.astimezone(UTC)


def utc_day(raw: str) -> date | None:
    moment = parse_instant(raw)
    return None if moment is None else moment.date()
