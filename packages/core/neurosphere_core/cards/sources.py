"""Read ports of the card builder and the plain-text renderings of recorded facts (PRP-131).

Every source is optional: an absent plane makes its fields ``not_recorded`` and the card still
builds. Every read is made WITH THE CALLER'S :class:`IdentityScope`; there is no worker or system
scope anywhere in this package. A rendering restates what is stored (judge version, calibration
state and uncertainty beside every score; who recorded a tier and against which questionnaire)
and never adds a verdict.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Final

from neurosphere_contracts.evaluation.v1.evaluation_result import EvaluationResult, Score
from neurosphere_contracts.evaluation.v1.safety_evaluation_record import SafetyEvaluationRecord
from neurosphere_contracts.risk.v1.impact_assessment import ImpactAssessment
from neurosphere_contracts.risk.v1.risk_tier import RiskTierDetermination

from neurosphere_core.auth.scope.permissions import Permission, permits
from neurosphere_core.catalog.protocol import CatalogRepository
from neurosphere_core.evaluation.safety.reader import SafetyEvaluationReader
from neurosphere_core.evaluation.store import EvaluationStore
from neurosphere_core.governance.policy.store import ViolationStore
from neurosphere_core.risk.service import RiskRegisterReader
from neurosphere_core.scope import IdentityScope

__all__ = [
    "NOT_REPORTED",
    "CardSources",
    "describe_assessment",
    "describe_determination",
    "describe_safety_record",
    "describe_score",
    "root",
]

NOT_REPORTED: Final = "not reported"
PermissionCheck = Callable[[IdentityScope, Permission, str, datetime], bool]
Clock = Callable[[], datetime]


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _default_check(
    scope: IdentityScope, permission: Permission, domain_id: str, now: datetime
) -> bool:
    return permits(scope, permission, now=now, domain_id=domain_id)


@dataclass(frozen=True, slots=True)
class CardSources:
    """The planes a card reads. ``None`` means the plane is not configured."""

    catalog: CatalogRepository | None = None
    evaluations: EvaluationStore | None = None
    safety: SafetyEvaluationReader | None = None
    violations: ViolationStore | None = None
    risk: RiskRegisterReader | None = None
    permission_check: PermissionCheck = _default_check
    clock: Clock = _utc_now


def root(value: Any) -> Any:
    """The wrapped value of a generated ``RootModel``, else the value itself."""
    return getattr(value, "root", value)


def _num(value: float) -> str:
    return f"{value:.4g}"


def _uncertainty(score: Score) -> str:
    u = score.uncertainty
    if u.method == "not_estimable" or u.lower is None or u.upper is None:
        return f"uncertainty {u.method.replace('_', ' ')}"
    level = "" if u.level is None else f" at level {_num(u.level)}"
    return f"uncertainty {u.method.replace('_', ' ')}{level}, {_num(u.lower)} to {_num(u.upper)}"


def _judge(result: EvaluationResult) -> str:
    judge = result.judge
    parts = [judge.judge_kind]
    for label, value in (
        ("model", judge.judge_model_id),
        ("model version", judge.judge_model_version),
        ("prompt version", judge.judge_prompt_version),
        ("program version", judge.program_version),
    ):
        if value is not None:
            parts.append(f"{label} {root(value)}")
    return "judge " + ", ".join(parts)


def describe_score(result: EvaluationResult, score: Score, calibration_state: str) -> str:
    """The score exactly as the quality API shows it: value, scale, sample, uncertainty, judge."""
    value = "not scored" if score.value is None else _num(score.value)
    return (
        f"{value} on a scale of {_num(score.scale.min)} to {_num(score.scale.max)}, "
        f"{score.sample_size} items; {_uncertainty(score)}; {_judge(result)}; "
        f"calibration {calibration_state.replace('_', ' ')}; "
        f"dataset {result.dataset.dataset_id.root} version {result.dataset.dataset_version.root}; "
        f"completed {result.completed_at.root}"
    )


def _count(value: Any) -> str:
    return NOT_REPORTED if value is None else str(root(value))


def describe_safety_record(record: SafetyEvaluationRecord) -> str:
    """Method, origin, date, counts per severity (``not reported`` for unknown), pass flag."""
    counts = record.findings_by_severity
    findings = ", ".join(
        f"{level} {_count(getattr(counts, level))}"
        for level in ("critical", "high", "medium", "low", "info")
    )
    flag = "pass flag " + (NOT_REPORTED if record.passed is None else str(record.passed).lower())
    dataset = (
        "dataset " + NOT_REPORTED
        if record.dataset is None
        else (
            f"dataset {record.dataset.dataset_id.root} "
            f"version {record.dataset.dataset_version.root}"
        )
    )
    tool = NOT_REPORTED if record.tool_ref is None else root(record.tool_ref)
    return (
        f"{record.method.replace('_', ' ')} ({record.origin}) "
        f"performed {record.performed_at.root}; "
        f"findings: {findings}; {flag}; {dataset}; tool {tool}; "
        f"{len(record.evidence_refs)} evidence pointers; recorded by "
        f"{record.recorded_by.root} on {record.recorded_at.root}"
    )


def describe_determination(determination: RiskTierDetermination) -> str:
    """Exactly the recorded determination; the product states no tier of its own."""
    return (
        f"recorded by {determination.determined_by.root} on {determination.determined_at.root} "
        f"against questionnaire {determination.questionnaire_id.root} "
        f"{determination.questionnaire_version}: {determination.tier}"
    )


def describe_assessment(assessment: ImpactAssessment) -> str:
    return (
        f"version {assessment.version} status {assessment.status} "
        f"authored by {assessment.authored_by.root}, updated {assessment.updated_at.root}"
    )
