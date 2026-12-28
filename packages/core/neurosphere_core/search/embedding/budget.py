"""Embedding spend caps (PRP-135, decided GD-30): per refresh and per day, checked BEFORE the call.

``RefreshAllowance.take(n)`` grants at most what both caps still allow and consumes it at once, so
a call is never made past a cap. A failed call refunds what it did not spend. The counter holds
numbers only.

The counter lives in this process's memory: it is not shared between replicas and it resets when
the process restarts, so the deployment-wide ceiling is replicas x the daily cap (issue 687 tracks
a shared counter). The runbook ``docs/runbooks/semantic-search.md`` states this for operators.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Final

__all__ = [
    "DEFAULT_MAX_ITEMS_PER_DAY",
    "DEFAULT_MAX_ITEMS_PER_REFRESH",
    "BudgetCounter",
    "EmbeddingBudget",
    "RefreshAllowance",
]

DEFAULT_MAX_ITEMS_PER_REFRESH: Final = 2000
DEFAULT_MAX_ITEMS_PER_DAY: Final = 20000


def _utc_now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True, slots=True)
class BudgetCounter:
    """The visible counter: what has been spent and what the caps are."""

    day: date
    used_today: int
    max_per_day: int
    max_per_refresh: int
    refresh_used: int
    exhausted_refreshes: int


class RefreshAllowance:
    """What one index refresh may still embed."""

    def __init__(self, budget: EmbeddingBudget) -> None:
        self._budget = budget
        self._used = 0
        self._exhausted = False

    @property
    def used(self) -> int:
        return self._used

    @property
    def exhausted(self) -> bool:
        """True once a request was cut short (or refused) by a cap."""
        return self._exhausted

    def take(self, wanted: int) -> int:
        granted = self._budget._grant(self, max(0, wanted))
        if granted < wanted:
            self._exhausted = True
        return granted

    def refund(self, count: int) -> None:
        self._budget._refund(self, max(0, count))


class EmbeddingBudget:
    """Per-refresh and per-day item caps with a visible counter."""

    def __init__(
        self,
        *,
        max_per_refresh: int = DEFAULT_MAX_ITEMS_PER_REFRESH,
        max_per_day: int = DEFAULT_MAX_ITEMS_PER_DAY,
        clock: Callable[[], datetime] = _utc_now,
    ) -> None:
        if max_per_refresh < 0 or max_per_day < 0:
            raise ValueError("caps must not be negative")
        self._max_refresh = max_per_refresh
        self._max_day = max_per_day
        self._clock = clock
        self._day = clock().date()
        self._used_today = 0
        self._last_refresh_used = 0
        self._exhausted_refreshes = 0

    def _roll(self) -> None:
        today = self._clock().date()
        if today != self._day:
            self._day = today
            self._used_today = 0

    def start_refresh(self) -> RefreshAllowance:
        self._roll()
        return RefreshAllowance(self)

    def _grant(self, allowance: RefreshAllowance, wanted: int) -> int:
        self._roll()
        granted = min(
            wanted,
            max(0, self._max_refresh - allowance._used),
            max(0, self._max_day - self._used_today),
        )
        allowance._used += granted
        self._used_today += granted
        self._last_refresh_used = allowance._used
        if granted < wanted and not allowance._exhausted:
            self._exhausted_refreshes += 1
        return granted

    def _refund(self, allowance: RefreshAllowance, count: int) -> None:
        count = min(count, allowance._used)
        allowance._used -= count
        self._used_today = max(0, self._used_today - count)

    def take_query(self) -> bool:
        """One query embedding counts against the daily cap only."""
        self._roll()
        if self._used_today >= self._max_day:
            return False
        self._used_today += 1
        return True

    def refund_query(self) -> None:
        self._used_today = max(0, self._used_today - 1)

    def counter(self) -> BudgetCounter:
        self._roll()
        return BudgetCounter(
            day=self._day,
            used_today=self._used_today,
            max_per_day=self._max_day,
            max_per_refresh=self._max_refresh,
            refresh_used=self._last_refresh_used,
            exhausted_refreshes=self._exhausted_refreshes,
        )
