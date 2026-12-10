"""Leaf definitions shared by ``policy_admin`` and ``policy_admin_cosmos`` (imports neither)."""

from __future__ import annotations

import re
from typing import Final

from neurosphere_core.errors import (
    DependencyTransientError,
    InvalidSchemaError,
    StaleVersionError,
    ValidationIssue,
)

FIRST_POLICY_VERSION: Final = "admin-1"
DEFAULT_LIST_LIMIT: Final = 200
MAX_LIST_LIMIT: Final = 1000
_MAX_VERSION_LENGTH: Final = 64
_TRAILING_NUMBER: Final = re.compile(r"^(.*?)(\d+)$")


def next_policy_version(current: str | None) -> str:
    """The head version after ``current``: its trailing number plus one, prefix kept.

    ``local-3`` -> ``local-4`` (the sandbox writer's form), ``2026.10.01-1`` -> ``2026.10.01-2``,
    ``None`` -> ``admin-1``; a version with no trailing number gains ``-1``. The result always
    differs from ``current`` and matches the ``PolicyHead`` grammar (refused if it would exceed
    64 characters, rather than wrapping back to a version an old cache entry may still carry).
    """
    if current is None:
        return FIRST_POLICY_VERSION
    match = _TRAILING_NUMBER.fullmatch(current)
    candidate = f"{match.group(1)}{int(match.group(2)) + 1}" if match else f"{current}-1"
    if len(candidate) > _MAX_VERSION_LENGTH:
        raise InvalidSchemaError(
            "policy version cannot be advanced",
            errors=[ValidationIssue("/policy_version", "next version exceeds 64 characters")],
            reason="policy_version_exhausted",
        )
    return candidate


def _check_limit(limit: int) -> int:
    if not 1 <= limit <= MAX_LIST_LIMIT:
        raise InvalidSchemaError(
            "limit out of range",
            errors=[ValidationIssue("/limit", f"limit must be 1..{MAX_LIST_LIMIT}")],
            reason="limit_out_of_range",
        )
    return limit


def _stale() -> StaleVersionError:
    return StaleVersionError(
        "the policy document changed since it was read", reason="policy_modified"
    )


def _unavailable() -> DependencyTransientError:
    return DependencyTransientError("policy store unavailable", reason="policy_store_unavailable")
