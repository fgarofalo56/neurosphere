"""What a workload may see of a decision (PRP-114 clarification 4, acceptance criterion 1).

:func:`redact_response` rebuilds the answer from an allow-list instead of trusting the decider's
object: each match keeps policy id, version, rule id, rule kind and effect only, and reason codes
come from a fixed vocabulary (anything else is dropped). PRP-99's response has no field for rule
parameters, display names, document URLs, subjects or exception ids, and this module adds none.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Final

from neurosphere_contracts.policy.v1.policy_decision_response import (
    PolicyDecisionMatch,
    PolicyDecisionResponse,
)
from neurosphere_core.governance.policy.decide import (
    CATALOG_UNAVAILABLE,
    EXCEPTION_APPLIED,
    EXCEPTIONS_PARTIAL,
    MATCHES_TRUNCATED,
    NO_RULE_MATCHED,
    RULE_MATCHED_AUDIT,
    RULE_MATCHED_ENFORCE,
    SNAPSHOT_UNAVAILABLE,
    STALE_SNAPSHOT,
)

from neurosphere_api.governance.decide.models import (
    AGENT_NOT_REGISTERED,
    SUBJECT_OUT_OF_SCOPE,
)

__all__ = ["ALLOWED_REASON_CODES", "MAX_REASON_CODES", "out_of_scope_codes", "redact_response"]

#: The response contract's ``reason_codes`` limit.
MAX_REASON_CODES: Final = 8
#: Every reason code a workload may receive (the decider's, then the route's own).
ALLOWED_REASON_CODES: Final = frozenset(
    {
        SNAPSHOT_UNAVAILABLE,
        STALE_SNAPSHOT,
        EXCEPTIONS_PARTIAL,
        CATALOG_UNAVAILABLE,
        RULE_MATCHED_ENFORCE,
        RULE_MATCHED_AUDIT,
        EXCEPTION_APPLIED,
        MATCHES_TRUNCATED,
        NO_RULE_MATCHED,
        AGENT_NOT_REGISTERED,
        SUBJECT_OUT_OF_SCOPE,
    }
)
_MATCH_FIELDS: Final = ("policy_id", "policy_version", "rule_id", "rule_kind", "effect")
#: Count codes are ``subject_out_of_scope_<n>`` with 1 <= n <= this (24 request subjects at most).
_MAX_COUNT: Final = 64


def out_of_scope_codes(count: int) -> list[str]:
    """``subject_out_of_scope`` plus ``subject_out_of_scope_<n>`` (the count, never the ids)."""
    if count <= 0:
        return []
    return [SUBJECT_OUT_OF_SCOPE, f"{SUBJECT_OUT_OF_SCOPE}_{min(count, _MAX_COUNT)}"]


def _allowed(code: str) -> bool:
    if code in ALLOWED_REASON_CODES:
        return True
    prefix = SUBJECT_OUT_OF_SCOPE + "_"
    if not code.startswith(prefix):
        return False
    tail = code[len(prefix) :]
    return tail.isdigit() and 1 <= int(tail) <= _MAX_COUNT and str(int(tail)) == tail


def _match(match: PolicyDecisionMatch) -> dict[str, object]:
    dumped = match.model_dump(mode="json")
    return {name: dumped[name] for name in _MATCH_FIELDS}


def redact_response(
    response: PolicyDecisionResponse, *, extra_reasons: Iterable[str] = ()
) -> PolicyDecisionResponse:
    """The workload-facing copy of ``response`` (see the module docstring).

    ``extra_reasons`` (the route's own codes) go first so a count is never cut off by the
    decider's codes; the list is capped at :data:`MAX_REASON_CODES` without repeats.
    """
    codes: list[str] = []
    for code in (*extra_reasons, *response.reason_codes):
        text = str(getattr(code, "root", code))
        if _allowed(text) and text not in codes:
            codes.append(text)
    dumped = response.model_dump(mode="json")
    return PolicyDecisionResponse.model_validate(
        {
            "schema_version": dumped["schema_version"],
            "decision_id": dumped["decision_id"],
            "decided_at": dumped["decided_at"],
            "effect": dumped["effect"],
            "mode": dumped["mode"],
            "matches": [_match(m) for m in response.matches],
            "reason_codes": codes[:MAX_REASON_CODES],
            "cache_ttl_seconds": dumped["cache_ttl_seconds"],
            "policy_set_digest": dumped["policy_set_digest"],
            "degraded": dumped["degraded"],
        }
    )
