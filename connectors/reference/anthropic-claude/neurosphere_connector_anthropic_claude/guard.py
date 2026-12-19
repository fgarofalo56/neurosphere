"""Content guard: nothing content-like, identifying, key-like or document-shaped leaves here.

Two layers. Parse time: ``models.py`` declares only verified metadata fields, so every other key
of a vendor payload is dropped when it is read. Output time (this module): every dumped usage
report and every inventory attribute map is re-checked, as ``otel-generic`` does for bodies, so a
future edit that lets a string through still fails closed. An output that fails the check is
dropped, never sent.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any, Final

__all__ = [
    "REPORT_KEYS",
    "ContentGuardError",
    "assert_aggregate_only",
    "assert_inventory_safe",
    "looks_secret",
]

#: Every key of a ``UsageReport`` and of one metric (usage-report.schema.json).
REPORT_KEYS: Final = frozenset(
    {
        "schema_version", "report_id", "cloud", "customer_id", "domain_id", "source_system",
        "connector_id", "period_start", "period_end", "granularity", "metrics",
        "per_user_available", "collected_at", "metric", "feature", "value", "unit", "currency",
        "suppressed_below",
    }
)  # fmt: skip
_EMAIL_OR_URL: Final = re.compile(r"@|://")
_FEATURE: Final = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
#: The documented Anthropic key prefix, a bearer-token shape and long unbroken base64-like runs.
_SECRET: Final = re.compile(r"(?i)sk-ant|bearer\s|x-api-key|[A-Za-z0-9+/_=-]{48,}")


class ContentGuardError(Exception):
    """An output holds an unknown key or a string shaped like content. Fixed message."""

    def __init__(self) -> None:
        super().__init__("output rejected by the content guard")


def looks_secret(text: str) -> bool:
    """True when ``text`` is shaped like a key, a key hint or a token."""
    return _SECRET.search(text) is not None


def _walk(node: Any, *, in_feature: bool = False) -> None:
    if isinstance(node, Mapping):
        for key, value in node.items():
            if key not in REPORT_KEYS:
                raise ContentGuardError
            _walk(value, in_feature=key == "feature")
    elif isinstance(node, list):
        for item in node:
            _walk(item)
    elif isinstance(node, str):
        if in_feature and not _FEATURE.fullmatch(node):
            raise ContentGuardError
        if len(node) > 256 or _EMAIL_OR_URL.search(node) or looks_secret(node):
            raise ContentGuardError


def assert_aggregate_only(report_json: Mapping[str, Any]) -> None:
    """Raise ``ContentGuardError`` unless every key is a schema key and no string looks like an
    email, a url or a key."""
    _walk(report_json)


def assert_inventory_safe(attributes: Mapping[str, object]) -> None:
    """Raise ``ContentGuardError`` unless every attribute is a scalar and no string looks like an
    email, a url or a key."""
    for key, value in attributes.items():
        if not isinstance(key, str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", key):
            raise ContentGuardError
        if value is None or isinstance(value, bool | int | float):
            continue
        if not isinstance(value, str):
            raise ContentGuardError
        if len(value) > 256 or _EMAIL_OR_URL.search(value) or looks_secret(value):
            raise ContentGuardError
