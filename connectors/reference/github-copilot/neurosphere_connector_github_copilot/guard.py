"""Content guard: nothing content-like, identifying or document-shaped leaves the connector.

Two layers. Parse time: ``models.py`` declares only verified metadata fields, so every other key
of a vendor payload is dropped when it is read. Output time (this module): the dumped usage
report is re-checked, as ``otel-generic`` does for bodies, so a future edit that lets a string
through still fails closed. A report that fails the check is dropped, never sent.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any, Final

__all__ = ["REPORT_KEYS", "ContentGuardError", "assert_aggregate_only"]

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


class ContentGuardError(Exception):
    """An output holds an unknown key or a string shaped like content. Fixed message."""

    def __init__(self) -> None:
        super().__init__("output rejected by the content guard")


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
        if len(node) > 256 or _EMAIL_OR_URL.search(node):
            raise ContentGuardError


def assert_aggregate_only(report_json: Mapping[str, Any]) -> None:
    """Raise ``ContentGuardError`` unless every key is a schema key and no string looks like an
    email, UPN, path or url."""
    _walk(report_json)
