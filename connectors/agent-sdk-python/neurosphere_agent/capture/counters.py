"""Process-wide capture counters. Numbers only."""

from __future__ import annotations

import threading
from typing import Final

__all__ = [
    "FAILED",
    "REDACTED_CREDENTIALS",
    "SENT",
    "SKIPPED_NO_POLICY",
    "capture_counters",
    "count",
    "reset",
]

SENT: Final = "capture.sent"
SKIPPED_NO_POLICY: Final = "capture.skipped_no_policy"
REDACTED_CREDENTIALS: Final = "capture.redacted_credentials"
FAILED: Final = "capture.failed"

_lock = threading.Lock()
_values: dict[str, int] = dict.fromkeys((SENT, SKIPPED_NO_POLICY, REDACTED_CREDENTIALS, FAILED), 0)


def count(name: str, amount: int = 1) -> None:
    with _lock:
        _values[name] += amount


def capture_counters() -> dict[str, int]:
    """Totals since the process started. Every counter is present, also at zero."""
    with _lock:
        return dict(_values)


def reset() -> None:
    """Back to zero (tests)."""
    with _lock:
        for name in _values:
            _values[name] = 0
