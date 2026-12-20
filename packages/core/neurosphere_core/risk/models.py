"""Names, ids and stored-record wrappers of the AI risk register (PRP-127).

Every record here is the CUSTOMER's statement: a system grouping, a tier a person recorded from a
questionnaire, an assessment a person wrote and another person reviewed. Nothing in this package
computes a tier, suggests one or states what a system "is" (owner decision GD-15).

Canonical ids: ``<cloud>:<customer>:neurosphere:ai_system:<ai_system_id>`` and
``<cloud>:<customer>:neurosphere:impact_assessment:<assessment_id>`` (a version adds
``/v<n>``, the HITL ``subject_ref`` of that version's review).
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from typing import Final

from neurosphere_contracts.risk.v1.ai_system import AiSystem
from neurosphere_contracts.risk.v1.impact_assessment import ImpactAssessment
from neurosphere_contracts.risk.v1.risk_tier import RiskTierDetermination

from neurosphere_core.errors import (
    ForbiddenError,
    InvalidSchemaError,
    NotFoundError,
    StaleVersionError,
    ValidationIssue,
)

__all__ = [
    "AI_SYSTEM_ENTITY_TYPE",
    "ASSESSMENT_NOT_EDITABLE",
    "ASSESSMENT_NOT_FOUND",
    "ASSESSMENT_REVIEW_ACTION_KIND",
    "ASSESSMENT_REVIEW_EXISTS",
    "DETERMINATION_ENTITY_TYPE",
    "IMPACT_ASSESSMENT_ENTITY_TYPE",
    "MEMBER_NOT_VISIBLE",
    "MEMBER_TYPES",
    "OPERATION_ASSESSMENT_DRAFT",
    "OPERATION_ASSESSMENT_REVIEW_APPLIED",
    "OPERATION_ASSESSMENT_SUBMIT",
    "OPERATION_DETERMINATION_RECORD",
    "OPERATION_SYSTEM_REGISTER",
    "OPERATION_SYSTEM_RETIRE",
    "OPERATION_SYSTEM_UPDATE",
    "PRECONDITION_REQUIRED",
    "SCHEMA_VERSION",
    "SYSTEM_NOT_FOUND",
    "UNKNOWN_CONTROL_ID",
    "StoredAssessment",
    "StoredDetermination",
    "StoredSystem",
    "ai_system_canonical_id",
    "assessment_canonical_id",
    "assessment_version_ref",
    "invalid",
    "new_slug",
    "not_found",
    "review_item_id_for",
    "stale",
]

SCHEMA_VERSION: Final = "1.0.0"

AI_SYSTEM_ENTITY_TYPE: Final = "ai_system"
IMPACT_ASSESSMENT_ENTITY_TYPE: Final = "impact_assessment"
DETERMINATION_ENTITY_TYPE: Final = "risk_determination"
#: HITL action kind of an assessment review (owner decision GD-47: the ``recommendation`` kind).
ASSESSMENT_REVIEW_ACTION_KIND: Final = "impact_assessment_review"
#: Catalog entity types an AI system may group.
MEMBER_TYPES: Final = frozenset({"agent", "agent_version", "model_deployment"})

OPERATION_SYSTEM_REGISTER: Final = "risk.system_register"
OPERATION_SYSTEM_UPDATE: Final = "risk.system_update"
OPERATION_SYSTEM_RETIRE: Final = "risk.system_retire"
OPERATION_DETERMINATION_RECORD: Final = "risk.determination_record"
OPERATION_ASSESSMENT_DRAFT: Final = "risk.assessment_draft"
OPERATION_ASSESSMENT_SUBMIT: Final = "risk.assessment_submit"
OPERATION_ASSESSMENT_REVIEW_APPLIED: Final = "risk.assessment_review_applied"

# Reason codes (the API maps them to the error taxonomy; never a message with customer text).
MEMBER_NOT_VISIBLE: Final = "member_not_visible"
UNKNOWN_CONTROL_ID: Final = "unknown_control_id"
SYSTEM_NOT_FOUND: Final = "ai_system_not_found"
ASSESSMENT_NOT_FOUND: Final = "impact_assessment_not_found"
ASSESSMENT_NOT_EDITABLE: Final = "impact_assessment_not_editable"
#: The version already has its review item (open or decided): its text is frozen, and a decided
#: item is never reused by a resubmit.
ASSESSMENT_REVIEW_EXISTS: Final = "impact_assessment_review_exists"
PRECONDITION_REQUIRED: Final = "precondition_required"

#: Fixed namespace of the deterministic review-item ids (never change).
_NAMESPACE: Final = uuid.UUID("4f6b2a1e-8c3d-4e5f-9a7b-1c2d3e4f5a6b")
_SLUG: Final = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")


def ai_system_canonical_id(cloud: str, customer_id: str, ai_system_id: str) -> str:
    return f"{cloud}:{customer_id}:neurosphere:{AI_SYSTEM_ENTITY_TYPE}:{ai_system_id}"


def assessment_canonical_id(cloud: str, customer_id: str, assessment_id: str) -> str:
    return f"{cloud}:{customer_id}:neurosphere:{IMPACT_ASSESSMENT_ENTITY_TYPE}:{assessment_id}"


def assessment_version_ref(cloud: str, customer_id: str, assessment_id: str, version: int) -> str:
    """HITL ``subject_ref`` of one assessment version (``.../<assessment_id>/v<n>``)."""
    return f"{assessment_canonical_id(cloud, customer_id, assessment_id)}/v{version}"


def review_item_id_for(customer_id: str, domain_id: str, assessment_id: str, version: int) -> str:
    """Deterministic HITL item id of a version's review: a retried submit finds the same item."""
    key = f"impact_assessment_review|{customer_id}|{domain_id}|{assessment_id}|{version}"
    return str(uuid.uuid5(_NAMESPACE, key))


def new_slug(prefix: str) -> str:
    """A fresh server-chosen id in the contract ``slug`` grammar (``<prefix>-<32 hex>``)."""
    value = f"{prefix}-{uuid.uuid4().hex}"
    if not _SLUG.fullmatch(value):  # pragma: no cover - prefixes are constants
        raise ValueError("bad id prefix")
    return value


def invalid(reason: str, pointer: str, detail: str) -> InvalidSchemaError:
    return InvalidSchemaError(detail, errors=[ValidationIssue(pointer, detail)], reason=reason)


def not_found(reason: str) -> NotFoundError:
    return NotFoundError("not found", reason=reason)


def stale(reason: str, detail: str = "the record changed") -> StaleVersionError:
    return StaleVersionError(detail, reason=reason)


def forbidden(reason: str, detail: str) -> ForbiddenError:
    return ForbiddenError(detail, reason=reason)


@dataclass(frozen=True, slots=True)
class StoredSystem:
    system: AiSystem
    etag: str


@dataclass(frozen=True, slots=True)
class StoredDetermination:
    determination: RiskTierDetermination
    etag: str


@dataclass(frozen=True, slots=True)
class StoredAssessment:
    """One assessment version plus store-only review facts (never in the contract record).

    ``review_reason`` is the reviewer's reason of a rejection (shown to the author, never
    audited); ``decided_by`` the reviewer's pseudonymous principal id.
    """

    assessment: ImpactAssessment
    etag: str
    review_reason: str | None = None
    decided_by: str | None = None
