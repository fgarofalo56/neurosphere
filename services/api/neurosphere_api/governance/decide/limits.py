"""Per-producer decision budget and the ``enforcement`` stored setting (PRP-114 clarification 7).

The decision route has its OWN token bucket per producer at
``EnforcementSetting.decide_rate_limit_per_minute`` (PRP-99, default 600): a burst of the full
minute's budget, refilled at ``rate / 60`` per second. It never takes an ingest token, and ingest
never takes one of these. When the stored rate changes the buckets are rebuilt at the new rate.

:class:`EnforcementSettings` reads the PRP-99 ``enforcement`` stored setting from the snapshot the
API loaded at start (``STORED_SETTINGS``). Until core lists ``enforcement`` among its loadable
setting keys the snapshot has no such entry and the contract defaults apply (TTL 60 s,
``fail_open``, 600 per minute).
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Final

from neurosphere_contracts.admin.v1.system_setting import EnforcementSetting
from neurosphere_core.admin.runtime import StoredSettingsSnapshot

from neurosphere_api.ingest.limits import TokenBucketLimiter

__all__ = [
    "DEFAULT_RATE_PER_MINUTE",
    "ENFORCEMENT_KEY",
    "DecideRateLimiter",
    "EnforcementSettings",
]

ENFORCEMENT_KEY: Final = "enforcement"
DEFAULT_RATE_PER_MINUTE: Final = 600


class EnforcementSettings:
    """``EnforcementSetting`` from a stored-settings snapshot, else the contract defaults.

    A disabled stored document (``enabled: false``) is ignored: the defaults apply, never a
    weaker value.
    """

    def __init__(self, snapshot: StoredSettingsSnapshot | None) -> None:
        self._snapshot = snapshot

    def __call__(self) -> EnforcementSetting:
        snapshot = self._snapshot
        entry = snapshot.entries.get(ENFORCEMENT_KEY) if snapshot is not None else None
        setting = entry.setting if entry is not None else None
        if setting is None or not setting.enabled or setting.enforcement is None:
            return EnforcementSetting()
        return setting.enforcement

    def rate_per_minute(self) -> int:
        value = self().decide_rate_limit_per_minute
        return value if isinstance(value, int) and value >= 1 else DEFAULT_RATE_PER_MINUTE

    def failure_mode(self) -> str:
        value = self().sdk_failure_mode
        return value if value in ("fail_open", "fail_closed") else "fail_open"


class DecideRateLimiter:
    """Per-producer token buckets at the current ``decide_rate_limit_per_minute``."""

    def __init__(
        self,
        rate_per_minute: Callable[[], int],
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._rate = rate_per_minute
        self._clock = clock
        self._current: int | None = None
        self._limiter: TokenBucketLimiter | None = None

    def acquire(self, producer_id: str) -> None:
        """Take one decision token; ``RateLimitedError`` (429 ``rate_limited``, Retry-After)."""
        rate = max(1, int(self._rate()))
        if self._limiter is None or rate != self._current:
            self._limiter = TokenBucketLimiter(rate / 60.0, rate, clock=self._clock)
            self._current = rate
        self._limiter.acquire("decide:" + producer_id)
