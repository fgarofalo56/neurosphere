"""A safety record derived from a stored evaluation result (PRP-131 item 1).

Stored facts only: the record names the evaluation (``evaluation:<id>``), its dataset (id and
version, also as a ``dataset:<id>@<version>`` pointer) and when it completed. It copies no score,
so a later change to how a score is shown cannot drift from the record; the card reads the score
from the evaluation itself. Counts and ``passed`` stay ``None``: a judged score is not a finding
count and not a pass flag.
"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from typing import Final

from neurosphere_contracts.evaluation.v1.evaluation_result import EvaluationResult
from neurosphere_contracts.evaluation.v1.safety_evaluation_record import SafetyEvaluationRecord

from neurosphere_core.errors import InvalidSchemaError, ValidationIssue
from neurosphere_core.evaluation.safety.models import SAFETY_SCHEMA_VERSION, validate_record

__all__ = [
    "NO_SAFETY_DIMENSION",
    "derived_record_id",
    "has_safety_dimension",
    "record_from_evaluation_result",
]

NO_SAFETY_DIMENSION: Final = "no_safety_dimension"


def has_safety_dimension(result: EvaluationResult) -> bool:
    return any(score.dimension == "safety" for score in result.scores)


def derived_record_id(
    customer_id: str, domain_id: str, evaluation_id: str, recorded_by: str
) -> str:
    """Deterministic per (evaluation, recording principal): a replay is a no-op."""
    material = "\x1f".join(("evaluation", customer_id, domain_id, evaluation_id, recorded_by))
    return "se-" + hashlib.sha256(material.encode("utf-8")).hexdigest()[:48]


def _ts(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def record_from_evaluation_result(
    result: EvaluationResult, recorded_by: str, now: datetime
) -> SafetyEvaluationRecord:
    """``origin: internal``, method ``content_safety_eval``, pointers to the stored result."""
    if not has_safety_dimension(result):
        raise InvalidSchemaError(
            "the evaluation has no safety dimension",
            errors=[ValidationIssue("/evaluation_id", "no safety dimension")],
            reason=NO_SAFETY_DIMENSION,
        )
    dataset_id = result.dataset.dataset_id.root
    dataset_version = result.dataset.dataset_version.root
    return validate_record(
        {
            "schema_version": SAFETY_SCHEMA_VERSION,
            "record_id": derived_record_id(
                result.customer_id, result.domain_id.root, result.evaluation_id.root, recorded_by
            ),
            "cloud": result.cloud,
            "customer_id": result.customer_id,
            "domain_id": result.domain_id.root,
            "subject_id": result.subject_id.root,
            "method": "content_safety_eval",
            "origin": "internal",
            "tool_ref": None,
            "attack_categories": [],
            "performed_at": result.completed_at.root,
            "performed_by": None,
            "findings_by_severity": {
                "critical": None,
                "high": None,
                "medium": None,
                "low": None,
                "info": None,
            },
            "passed": None,
            "evidence_refs": [
                f"evaluation:{result.evaluation_id.root}",
                f"dataset:{dataset_id}@{dataset_version}",
            ],
            "imported_artifact_sha256": None,
            "dataset": {"dataset_id": dataset_id, "dataset_version": dataset_version},
            "recorded_by": recorded_by,
            "recorded_at": _ts(now),
        }
    )
