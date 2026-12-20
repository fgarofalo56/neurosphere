"""Names, ids and records of owner re-attestation campaigns (PRP-130).

A *campaign* (core-local, not a wire contract: PRP-130 clarification 1) asks the accountable
person of every in-scope subject (an owner record for ``owner_recertification``, an agent for
``agent_attestation``) to make a statement by a due date. Each subject gets one *obligation* per
cycle: the PRP-110 ``Attestation`` contract record plus a few worker-owned fields
(:class:`ObligationMeta`). An obligation that is ``attested`` or ``waived`` is SEALED: no store
call replaces or deletes it (see :mod:`neurosphere_core.catalog.attestation.state`).

Ids are deterministic so a worker rerun, or two workers racing, produce exactly one obligation
per subject per campaign cycle: ``att-<32 hex>`` over (customer, domain, campaign, subject,
cycle). Canonical ids (``<cloud>:<customer>:neurosphere:<type>:<id>``) are the HITL
``subject_ref`` and the notification subject.

Audit details, notifications and log lines carry ids and reason codes only; never a statement
text, a campaign title, an owner name or a note.
"""

from __future__ import annotations

import hashlib
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated, Final, Literal

from neurosphere_contracts.risk.v1.attestation import Attestation
from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr, model_validator

from neurosphere_core.errors import (
    InvalidSchemaError,
    NotFoundError,
    StaleVersionError,
    ValidationIssue,
)

__all__ = [
    "ALLOWED_STATEMENTS",
    "ATTESTATION_ENTITY_TYPE",
    "ATTESTATION_NOT_FOUND",
    "ATTESTATION_SEALED",
    "CAMPAIGN_ENTITY_TYPE",
    "CAMPAIGN_NOT_EDITABLE",
    "CAMPAIGN_NOT_FOUND",
    "DOCUMENT_EXISTS",
    "DOCUMENT_MODIFIED",
    "KINDS",
    "OPERATION_ATTEST",
    "OPERATION_CAMPAIGN_ACTIVATE",
    "OPERATION_CAMPAIGN_CLOSE",
    "OPERATION_CAMPAIGN_CREATE",
    "OPERATION_ESCALATE",
    "OPERATION_OVERDUE",
    "OPERATION_OWNER_STAMP",
    "OPERATION_RETIRE_REVIEW",
    "OPERATION_WAIVE",
    "OVERDUE_REVIEW_ACTION_KIND",
    "PERSON_REQUIRED",
    "PRECONDITION_REQUIRED",
    "RETIRE_REVIEW_ACTION_KIND",
    "SCHEMA_VERSION",
    "STATEMENTS",
    "AttestationCampaign",
    "CampaignSelector",
    "Kind",
    "Obligation",
    "ObligationMeta",
    "ReviewState",
    "Statement",
    "Status",
    "StoredCampaign",
    "StoredObligation",
    "attestation_canonical_id",
    "campaign_canonical_id",
    "correction_id",
    "format_ts",
    "invalid",
    "not_found",
    "obligation_id",
    "parse_ts",
    "review_item_id_for",
    "stale",
]

SCHEMA_VERSION: Final = "1.0.0"
ATTESTATION_ENTITY_TYPE: Final = "attestation"
CAMPAIGN_ENTITY_TYPE: Final = "attestation_campaign"

Kind = Literal["owner_recertification", "agent_attestation"]
Status = Literal["pending", "attested", "overdue", "waived"]
Statement = Literal["still_owned", "still_needed", "config_reviewed", "retire_requested"]
ReviewState = Literal["open", "approved", "rejected", "refused", "expired"]
KINDS: Final[tuple[Kind, ...]] = ("owner_recertification", "agent_attestation")
STATEMENTS: Final[tuple[Statement, ...]] = (
    "still_owned",
    "still_needed",
    "config_reviewed",
    "retire_requested",
)
#: Statements an owner record can carry (an owner is not "needed" or "configured").
ALLOWED_STATEMENTS: Final[dict[str, frozenset[str]]] = {
    "owner_recertification": frozenset({"still_owned", "retire_requested"}),
    "agent_attestation": frozenset(STATEMENTS),
}

#: HITL action kinds (owner decision GD-47: the existing ``recommendation`` kind, no new kind).
OVERDUE_REVIEW_ACTION_KIND: Final = "attestation_overdue_review"
RETIRE_REVIEW_ACTION_KIND: Final = "attestation_retire_review"

OPERATION_CAMPAIGN_CREATE: Final = "attestation.campaign_create"
OPERATION_CAMPAIGN_ACTIVATE: Final = "attestation.campaign_activate"
OPERATION_CAMPAIGN_CLOSE: Final = "attestation.campaign_close"
OPERATION_ATTEST: Final = "attestation.record"
OPERATION_OVERDUE: Final = "attestation.overdue"
OPERATION_WAIVE: Final = "attestation.waive"
OPERATION_ESCALATE: Final = "attestation.escalate"
OPERATION_OWNER_STAMP: Final = "attestation.owner_stamp"
OPERATION_RETIRE_REVIEW: Final = "attestation.retire_review"

# Reason codes (the API maps them to the error taxonomy; never a message with customer text).
ATTESTATION_NOT_FOUND: Final = "attestation_not_found"
CAMPAIGN_NOT_FOUND: Final = "attestation_campaign_not_found"
CAMPAIGN_NOT_EDITABLE: Final = "attestation_campaign_not_editable"
ATTESTATION_SEALED: Final = "attestation_sealed"
DOCUMENT_EXISTS: Final = "attestation_document_exists"
DOCUMENT_MODIFIED: Final = "attestation_document_modified"
PERSON_REQUIRED: Final = "person_required"
PRECONDITION_REQUIRED: Final = "precondition_required"

#: Fixed namespace of the deterministic review-item ids (never change).
_NAMESPACE: Final = uuid.UUID("7d1c9e52-3b6a-4f08-a4d1-5e29c8b07f13")
_SLUG: Final = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
_TAG: Final = r"^[a-z0-9][a-z0-9._:-]{0,63}$"
_PERSON: Final = r"^(commercial|government):[a-z0-9._-]{1,128}:entra:person:p-[0-9a-f]{64}$"
_TS: Final = r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z$"


def parse_ts(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def format_ts(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def attestation_canonical_id(cloud: str, customer_id: str, attestation_id: str) -> str:
    return f"{cloud}:{customer_id}:neurosphere:{ATTESTATION_ENTITY_TYPE}:{attestation_id}"


def campaign_canonical_id(cloud: str, customer_id: str, campaign_id: str) -> str:
    return f"{cloud}:{customer_id}:neurosphere:{CAMPAIGN_ENTITY_TYPE}:{campaign_id}"


def _digest(*parts: object) -> str:
    return hashlib.sha256("|".join(str(p) for p in parts).encode("utf-8")).hexdigest()


def obligation_id(
    customer_id: str, domain_id: str, campaign_id: str, subject_id: str, cycle: int
) -> str:
    """Deterministic id of one subject's obligation in one campaign cycle."""
    return (
        "att-" + _digest("obligation", customer_id, domain_id, campaign_id, subject_id, cycle)[:32]
    )


def correction_id(original_id: str, number: int) -> str:
    """Id of the ``number``-th correction of an attested obligation (create-only, so unique)."""
    return "att-" + _digest("correction", original_id, number)[:32]


def review_item_id_for(kind: str, customer_id: str, domain_id: str, attestation_id: str) -> str:
    """Deterministic HITL item id: one review per obligation and review purpose."""
    return str(uuid.uuid5(_NAMESPACE, f"{kind}|{customer_id}|{domain_id}|{attestation_id}"))


def invalid(reason: str, pointer: str, detail: str) -> InvalidSchemaError:
    return InvalidSchemaError(detail, errors=[ValidationIssue(pointer, detail)], reason=reason)


def not_found(reason: str) -> NotFoundError:
    return NotFoundError("not found", reason=reason)


def stale(reason: str, detail: str = "the record changed") -> StaleVersionError:
    return StaleVersionError(detail, reason=reason)


class CampaignSelector(BaseModel):
    """Which subjects of the campaign's domain are asked. Empty tags select every active one."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    tags: Annotated[
        tuple[Annotated[StrictStr, Field(pattern=_TAG)], ...], Field(max_length=20)
    ] = ()
    """A subject needs at least one of these tags (empty: no tag filter)."""


class AttestationCampaign(BaseModel):
    """One campaign (core-local record; PRP-110 has no campaign schema)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    campaign_id: Annotated[StrictStr, Field(pattern=_SLUG.pattern)]
    cloud: Literal["commercial", "government"]
    customer_id: Annotated[StrictStr, Field(min_length=1, max_length=128)]
    domain_id: Annotated[StrictStr, Field(min_length=1, max_length=512)]
    title: Annotated[StrictStr, Field(min_length=1, max_length=120)]
    attestation_kind: Kind
    selector: CampaignSelector = CampaignSelector()
    first_due_at: Annotated[StrictStr, Field(pattern=_TS)]
    cadence_days: Annotated[StrictInt, Field(ge=7, le=730)] | None = None
    """Days between cycles; ``None`` runs a single cycle."""
    reminder_offsets_days: Annotated[
        tuple[Annotated[StrictInt, Field(ge=1, le=90)], ...], Field(max_length=5)
    ] = ()
    """Reminders go out this many days before ``due_at`` (descending)."""
    escalation_days: Annotated[StrictInt, Field(ge=1, le=90)] = 7
    """Days after ``due_at`` an overdue obligation opens its HITL review."""
    valid_for_days: Annotated[StrictInt, Field(ge=30, le=730)] = 365
    """For ``owner_recertification``: the ``recertify_by`` window the owner stamp applies."""
    status: Literal["draft", "active", "closed"] = "draft"
    version: Annotated[StrictInt, Field(ge=1)] = 1
    created_by: Annotated[StrictStr, Field(pattern=_PERSON)]
    created_at: Annotated[StrictStr, Field(pattern=_TS)]
    updated_at: Annotated[StrictStr, Field(pattern=_TS)]
    activated_at: Annotated[StrictStr, Field(pattern=_TS)] | None = None
    closed_at: Annotated[StrictStr, Field(pattern=_TS)] | None = None

    @model_validator(mode="after")
    def _coherent(self) -> AttestationCampaign:
        offsets = self.reminder_offsets_days
        if list(offsets) != sorted(set(offsets), reverse=True):
            raise ValueError("reminder offsets must be distinct and descending")
        if self.cadence_days is not None and offsets and offsets[0] >= self.cadence_days:
            raise ValueError("a reminder offset must be shorter than the cadence")
        return self


@dataclass(frozen=True, slots=True)
class StoredCampaign:
    campaign: AttestationCampaign
    etag: str


class ObligationMeta(BaseModel):
    """Worker- and service-owned fields next to the contract record. Ids and counts only."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    subject_type: Literal["agent", "agent_version", "owner"]
    cycle: Annotated[StrictInt, Field(ge=1)] = 1
    owner_person_ids: tuple[Annotated[StrictStr, Field(pattern=_PERSON)], ...] = ()
    """Person owners at materialization (a snapshot: attest time re-resolves them)."""
    curator_attests: bool = False
    """True when a non-person owner (group, team, service principal) is accountable."""
    reminders_sent: tuple[StrictInt, ...] = ()
    overdue_at: Annotated[StrictStr, Field(pattern=_TS)] | None = None
    review_item_id: Annotated[StrictStr, Field(max_length=64)] | None = None
    review_state: ReviewState | None = None
    waived_at: Annotated[StrictStr, Field(pattern=_TS)] | None = None
    waived_reviewer: Annotated[StrictStr, Field(max_length=128)] | None = None
    """Pseudonym of the reviewer whose approval waived the obligation."""
    corrects: Annotated[StrictStr, Field(pattern=r"^att-[0-9a-f]{32}$")] | None = None
    """Set on a correction: the attested obligation it follows."""


class Obligation(BaseModel):
    """The contract record plus its meta. ``attestation.status`` is the obligation's state."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    attestation: Attestation
    meta: ObligationMeta

    @property
    def attestation_id(self) -> str:
        return self.attestation.attestation_id.root

    @property
    def status(self) -> str:
        return self.attestation.status

    @property
    def domain_id(self) -> str:
        return self.attestation.domain_id.root

    @property
    def subject_id(self) -> str:
        return self.attestation.subject_id


@dataclass(frozen=True, slots=True)
class StoredObligation:
    obligation: Obligation
    etag: str
