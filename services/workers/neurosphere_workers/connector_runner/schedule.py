"""Per-config schedule: interval, bounded jitter and exponential backoff (PRP-117).

Pure logic over an injected clock and random source, so tests run on a fake clock. Each config has
its own entry: one slow or failing config never moves another one's due time.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final

from neurosphere_connector import ConnectorDescriptor
from neurosphere_connector.descriptor import MAX_INTERVAL_SECONDS
from neurosphere_contracts.admin.v1.connector_config import ConnectorConfig

from neurosphere_workers.connector_runner.reasons import is_dependency_unavailable
from neurosphere_workers.connector_runner.settings import RunnerSettings

__all__ = [
    "INTERVAL_KEY",
    "MAX_INTERVAL_SECONDS",
    "SHORT_RETRIES",
    "Schedule",
    "interval_seconds",
]

INTERVAL_KEY: Final = "interval_seconds"
#: Failures in a row on an unavailable dependency that are retried on the backoff alone.
SHORT_RETRIES: Final = 5


def interval_seconds(config: ConnectorConfig, descriptor: ConnectorDescriptor) -> int:
    """The config's ``interval_seconds`` setting, else the default; never below the minimum."""
    raw = config.settings.get(INTERVAL_KEY)
    value = getattr(raw, "root", raw)
    chosen = value if isinstance(value, int) and not isinstance(value, bool) else None
    interval = chosen if chosen is not None else descriptor.default_interval_seconds
    return max(descriptor.min_interval_seconds, min(interval, MAX_INTERVAL_SECONDS))


@dataclass(slots=True)
class _Entry:
    next_due: datetime
    failures: int = 0


class Schedule:
    def __init__(
        self,
        settings: RunnerSettings,
        *,
        clock: Callable[[], datetime],
        rng: Callable[[], float],
    ) -> None:
        self._settings = settings
        self._clock = clock
        self._rng = rng
        self._entries: dict[str, _Entry] = {}

    def is_due(self, config_id: str) -> bool:
        entry = self._entries.get(config_id)
        return entry is None or self._clock() >= entry.next_due

    def next_due(self, config_id: str) -> datetime | None:
        entry = self._entries.get(config_id)
        return entry.next_due if entry is not None else None

    def failures(self, config_id: str) -> int:
        entry = self._entries.get(config_id)
        return entry.failures if entry is not None else 0

    def _jittered(self, seconds: float) -> timedelta:
        spread = seconds * self._settings.jitter_percent / 100 * min(max(self._rng(), 0.0), 1.0)
        return timedelta(seconds=seconds + spread)

    def backoff_seconds(self, failures: int) -> float:
        s = self._settings
        return min(s.backoff_cap_seconds, s.backoff_base_seconds * 2 ** min(failures - 1, 32))

    def succeeded(self, config_id: str, interval: int) -> None:
        self._entries[config_id] = _Entry(self._clock() + self._jittered(interval), 0)

    def failure_wait(
        self, failures: int, interval: int, reason: str | None, *, retryable: bool = True
    ) -> float:
        """Seconds to wait after ``failures`` failed runs in a row.

        An unavailable dependency is retried after the backoff (never longer than the interval)
        for the first :data:`SHORT_RETRIES` failures. Every other failure, and a dependency that
        stays down, waits at least the interval.
        """
        backoff = self.backoff_seconds(failures)
        if failures <= SHORT_RETRIES and is_dependency_unavailable(reason, retryable=retryable):
            return min(float(interval), backoff)
        return max(float(interval), backoff)

    def failed(
        self,
        config_id: str,
        interval: int,
        reason: str | None = None,
        *,
        failures: int = 0,
        retryable: bool = True,
    ) -> None:
        """Count one failed run; ``failures`` is the total the stored status already implies."""
        total = max(failures, self.failures(config_id) + 1)
        wait = self.failure_wait(total, interval, reason, retryable=retryable)
        self._entries[config_id] = _Entry(self._clock() + self._jittered(wait), total)

    def deferred(self, config_id: str, wait_seconds: float) -> None:
        """Another replica holds the lease: look again soon (no failure counted).

        The caller passes at most the lease lifetime, so a holder that died is replaced quickly;
        the stored status (not this entry) decides whether a run is really due.
        """
        failures = self.failures(config_id)
        self._entries[config_id] = _Entry(self._clock() + self._jittered(wait_seconds), failures)

    def not_due_until(self, config_id: str, due: datetime) -> None:
        """The stored status says the config is not due yet: wait the real remaining time."""
        self._entries[config_id] = _Entry(due, self.failures(config_id))
