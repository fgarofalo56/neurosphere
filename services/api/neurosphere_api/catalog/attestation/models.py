"""Bodies and views of the attestation routes (PRP-130 item 5).

Views are plain API models, never the ``risk/v1`` contract classes (reusing those as response
models would add or rename OpenAPI components shared with other areas). Bodies carry only what
the caller may choose and refuse anything else (``extra="forbid"``): the attestor, time, status,
campaign, cycle and every id are the server's. A body that names an attestor is a 422.

An obligation view says what is recorded: the status, the statement code, the pseudonymous
attestor id and time. ``is_mine`` is true when the CALLER is one of the person owners recorded
on the obligation; the owner list itself is not returned.

No ``from __future__ import annotations``: FastAPI inspects these models.
"""

from typing import Annotated, Any, Literal

from neurosphere_core.catalog.attestation import StoredCampaign, StoredObligation
from pydantic import BaseModel, ConfigDict, Field

__all__ = [
    "AttestBody",
    "CampaignBody",
    "CampaignList",
    "CampaignView",
    "EvidenceRow",
    "EvidenceView",
    "ObligationList",
    "ObligationView",
    "campaign_view",
    "evidence_view",
    "obligation_view",
]

_SLUG = r"^[a-z0-9][a-z0-9._-]{0,63}$"
_TAG = r"^[a-z0-9][a-z0-9._:-]{0,63}$"
_TS = r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z$"
_EVIDENCE = r"^[A-Za-z0-9._:/=#-]{1,256}$"


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CampaignBody(_Body):
    """``POST .../campaigns``: a new draft. Who created it comes from the server."""

    campaign_id: Annotated[str, Field(pattern=_SLUG)]
    title: Annotated[str, Field(min_length=1, max_length=120)]
    attestation_kind: Literal["owner_recertification", "agent_attestation"]
    first_due_at: Annotated[str, Field(pattern=_TS)]
    tags: Annotated[list[Annotated[str, Field(pattern=_TAG)]], Field(max_length=20)] = []
    cadence_days: Annotated[int, Field(ge=7, le=730)] | None = None
    reminder_offsets_days: Annotated[
        list[Annotated[int, Field(ge=1, le=90)]], Field(max_length=5)
    ] = []
    escalation_days: Annotated[int, Field(ge=1, le=90)] = 7
    valid_for_days: Annotated[int, Field(ge=30, le=730)] = 365


class AttestBody(_Body):
    """``POST .../attest``: the statement. The attestor is the caller, never a body field."""

    statement_code: Literal["still_owned", "still_needed", "config_reviewed", "retire_requested"]
    evidence_ids: Annotated[
        list[Annotated[str, Field(pattern=_EVIDENCE)]], Field(max_length=49)
    ] = []
    correct: bool = False
    """True writes a NEW record that follows a sealed one; it never edits it."""


class CampaignView(BaseModel):
    campaign_id: str
    domain_id: str
    title: str
    attestation_kind: str
    tags: list[str]
    first_due_at: str
    cadence_days: int | None
    reminder_offsets_days: list[int]
    escalation_days: int
    valid_for_days: int
    status: Literal["draft", "active", "closed"]
    version: int
    created_at: str
    updated_at: str
    activated_at: str | None
    closed_at: str | None
    etag: str


class CampaignList(BaseModel):
    """``available`` is false (with a reason code) when campaigns are not configured."""

    available: bool
    unavailable_reason: str | None = None
    items: list[CampaignView]
    truncated: bool


class ObligationView(BaseModel):
    attestation_id: str
    canonical_id: str
    campaign_id: str | None
    domain_id: str
    subject_id: str
    attestation_kind: str
    cycle: int
    status: Literal["pending", "attested", "overdue", "waived"]
    statement_code: str | None
    due_at: str
    attested_by: str | None
    attested_at: str | None
    evidence_ids: list[str]
    corrects: str | None
    overdue_at: str | None
    waived_at: str | None
    review_item_id: str | None
    review_state: str | None
    is_mine: bool
    curator_attests: bool
    owner_count: int
    etag: str


class ObligationList(BaseModel):
    available: bool
    unavailable_reason: str | None = None
    items: list[ObligationView]
    truncated: bool


class EvidenceRow(BaseModel):
    attestation_id: str
    attestation_kind: str
    status: str
    cycle: int
    due_at: str
    attested_at: str | None
    attested_by: str | None
    statement_code: str | None
    corrects: str | None


class EvidenceView(BaseModel):
    """Counts and ids with a digest; no names, notes or titles, no verdict, no percentage."""

    campaign_id: str
    domain_id: str
    attestation_kind: str
    campaign_status: str
    generated_at: str
    counts: dict[str, int]
    total: int
    truncated: bool
    attestations: list[EvidenceRow]
    sha256: str


def campaign_view(stored: StoredCampaign) -> CampaignView:
    c = stored.campaign
    return CampaignView(
        campaign_id=c.campaign_id,
        domain_id=c.domain_id,
        title=c.title,
        attestation_kind=c.attestation_kind,
        tags=list(c.selector.tags),
        first_due_at=c.first_due_at,
        cadence_days=c.cadence_days,
        reminder_offsets_days=list(c.reminder_offsets_days),
        escalation_days=c.escalation_days,
        valid_for_days=c.valid_for_days,
        status=c.status,
        version=c.version,
        created_at=c.created_at,
        updated_at=c.updated_at,
        activated_at=c.activated_at,
        closed_at=c.closed_at,
        etag=stored.etag,
    )


def obligation_view(
    stored: StoredObligation, *, canonical_id: str, caller: str | None
) -> ObligationView:
    item = stored.obligation
    record = item.attestation
    meta = item.meta
    return ObligationView(
        attestation_id=item.attestation_id,
        canonical_id=canonical_id,
        campaign_id=record.campaign_id,
        domain_id=item.domain_id,
        subject_id=record.subject_id,
        attestation_kind=record.attestation_kind,
        cycle=meta.cycle,
        status=record.status,
        statement_code=record.statement_code,
        due_at=record.due_at.root,
        attested_by=None if record.attested_by is None else record.attested_by.root,
        attested_at=None if record.attested_at is None else record.attested_at.root,
        evidence_ids=[e.root for e in record.evidence_ids],
        corrects=meta.corrects,
        overdue_at=meta.overdue_at,
        waived_at=meta.waived_at,
        review_item_id=meta.review_item_id,
        review_state=meta.review_state,
        is_mine=caller is not None and caller in meta.owner_person_ids,
        curator_attests=meta.curator_attests,
        owner_count=len(meta.owner_person_ids),
        etag=stored.etag,
    )


def evidence_view(body: dict[str, Any]) -> EvidenceView:
    return EvidenceView.model_validate(body)
