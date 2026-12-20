"""Settings, statuses and the reason-code vocabulary of the registration check (PRP-129).

Every status a check reports carries one reason code from :data:`REASON_CODES`; nothing else
(no names, no violation text, no tier value) reaches the response. The decision table lives in
:func:`decide`.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Final, Literal

__all__ = [
    "CHECK_NAMES",
    "DEFAULT_FAIL_ON",
    "REASON_CODES",
    "SEVERITY_RANK",
    "CheckName",
    "CheckOutcome",
    "CheckSettings",
    "CheckStatus",
    "Decision",
    "decide",
]

CheckName = Literal["registered", "approved", "policy_clean", "risk_assessed", "safety_evaluated"]
CheckStatus = Literal["pass", "fail", "warn", "not_applicable", "unknown"]
Severity = Literal["low", "medium", "high", "critical"]

#: Response order of the checks (one entry per check, always all five).
CHECK_NAMES: Final[tuple[CheckName, ...]] = (
    "registered",
    "approved",
    "policy_clean",
    "risk_assessed",
    "safety_evaluated",
)
#: ``NS_GOV_CHECK_FAIL_ON`` default (PRP-129 clarification 3).
DEFAULT_FAIL_ON: Final[frozenset[CheckName]] = frozenset({"registered", "approved", "policy_clean"})
SEVERITY_RANK: Final[dict[str, int]] = {"low": 0, "medium": 1, "high": 2, "critical": 3}

#: Every reason code a check may report, by check. Tests pin each one.
REASON_CODES: Final[dict[CheckName, frozenset[str]]] = {
    "registered": frozenset(
        {
            "registered",
            "not_registered",
            "version_not_found",
            "version_deprecated",
            "version_retired",
            "agent_deprecated",
            "agent_retired",
            "config_hash_mismatch",
            "semver_mismatch",
            "ambiguous_version",
            "lookup_truncated",
            "catalog_unavailable",
            "check_error",
        }
    ),
    "approved": frozenset(
        {
            "approved",
            "approval_pending",
            "approval_rejected",
            "approval_suspended",
            "approval_required",
            "approval_not_required",
            "approval_rule_unavailable",
            "policy_plane_unavailable",
            "version_not_specified",
            "not_registered",
            "check_error",
        }
    ),
    "policy_clean": frozenset(
        {
            "no_open_violations",
            "open_violations",
            "violations_truncated",
            "policy_plane_unavailable",
            "not_registered",
            "check_error",
        }
    ),
    "risk_assessed": frozenset(
        {
            "risk_recorded",
            "no_ai_system",
            "no_risk_determination",
            "assessment_not_approved",
            "risk_register_unavailable",
            "not_registered",
            "check_error",
        }
    ),
    "safety_evaluated": frozenset(
        {
            "safety_evaluated",
            "no_safety_evaluation",
            "safety_records_unavailable",
            "not_registered",
            "check_error",
        }
    ),
}


@dataclass(frozen=True, slots=True)
class CheckOutcome:
    """One check's answer: status, reason code and an evidence pointer (or ``None``)."""

    check: CheckName
    status: CheckStatus
    reason_code: str
    evidence_ref: str | None = None

    def __post_init__(self) -> None:
        if self.reason_code not in REASON_CODES[self.check]:
            raise ValueError(f"reason code not in the {self.check} vocabulary")


def _names(values: Iterable[str]) -> frozenset[CheckName]:
    known = set(CHECK_NAMES)
    out: set[CheckName] = set()
    for value in values:
        if value not in known:
            raise ValueError("unknown check name")
        out.add(value)  # type: ignore[arg-type]
    return frozenset(out)


@dataclass(frozen=True, slots=True)
class CheckSettings:
    """``NS_GOV_CHECK_FAIL_ON``, ``NS_GOV_CHECK_MIN_SEVERITY`` and
    ``NS_RISK_ASSESSMENT_REQUIRED_TIERS`` (empty by default: the customer decides, GD-36)."""

    fail_on: frozenset[CheckName] = DEFAULT_FAIL_ON
    min_severity: Severity = "high"
    required_assessment_tiers: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        object.__setattr__(self, "fail_on", _names(self.fail_on))
        if self.min_severity not in SEVERITY_RANK:
            raise ValueError("min_severity must be low, medium, high or critical")


@dataclass(frozen=True, slots=True)
class Decision:
    result: Literal["pass", "fail", "warn"]
    exit_code: Literal[0, 1, 2]


def decide(outcomes: Iterable[CheckOutcome], fail_on: frozenset[CheckName]) -> Decision:
    """The PRP-129 decision table.

    Any check in ``fail_on`` that failed -> ``fail``/1. Otherwise any check in ``fail_on`` that
    is ``unknown`` -> ``warn``/2 (could not decide). Otherwise ``warn``/0 when some other check
    did not pass (``fail``, ``warn`` or ``unknown`` outside ``fail_on``, or ``warn`` inside it),
    else ``pass``/0. ``not_applicable`` never lowers the result.
    """
    items = list(outcomes)
    if any(o.check in fail_on and o.status == "fail" for o in items):
        return Decision("fail", 1)
    if any(o.check in fail_on and o.status == "unknown" for o in items):
        return Decision("warn", 2)
    if any(o.status in ("fail", "warn", "unknown") for o in items):
        return Decision("warn", 0)
    return Decision("pass", 0)
