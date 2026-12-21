"""Environment settings of the product metrics (PRP-134 items 3 and 5).

Read per call from the process environment so a test can change them. A missing, malformed or
out-of-range value falls back to its default; nothing here raises.

* ``NS_METRICS_MIN_GROUP`` (default 3, floor 2): groups smaller than this are suppressed. A floor
  of 2 keeps a deployment from turning suppression into "show one person".
* ``NS_METRICS_USAGE_ENABLED`` (default true): ``false`` stops recording.
* ``NS_METRICS_USAGE_TTL_DAYS`` (default 120, 1 to 366): lifetime of usage documents.
* ``NS_METRICS_DIGEST_SALT`` (optional): see :mod:`neurosphere_core.product_metrics.digest`.
"""

from __future__ import annotations

import os
from typing import Final

__all__ = [
    "DEFAULT_MIN_GROUP",
    "DEFAULT_TTL_DAYS",
    "digest_salt",
    "min_group",
    "ttl_days",
    "usage_enabled",
]

DEFAULT_MIN_GROUP: Final = 3
MIN_GROUP_FLOOR: Final = 2
DEFAULT_TTL_DAYS: Final = 120
_FALSE: Final = frozenset({"0", "false", "no", "off"})


def _int(name: str, default: int, low: int, high: int) -> int:
    raw = os.environ.get(name, "").strip()
    try:
        value = int(raw) if raw else default
    except ValueError:
        return default
    return value if low <= value <= high else default


def min_group() -> int:
    return _int("NS_METRICS_MIN_GROUP", DEFAULT_MIN_GROUP, MIN_GROUP_FLOOR, 1000)


def ttl_days() -> int:
    return _int("NS_METRICS_USAGE_TTL_DAYS", DEFAULT_TTL_DAYS, 1, 366)


def usage_enabled() -> bool:
    raw = os.environ.get("NS_METRICS_USAGE_ENABLED", "").strip().lower()
    return raw not in _FALSE


def digest_salt() -> str:
    return os.environ.get("NS_METRICS_DIGEST_SALT", "")
