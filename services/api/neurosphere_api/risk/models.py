"""Bodies and views of the AI risk register routes (PRP-127 item 4).

Views are plain API models, never the ``risk/v1`` contract classes (reusing those as response
models would add or rename OpenAPI components shared with other areas). Bodies carry only what
the caller may choose: identity, customer, cloud, domain (the path), versions, states,
timestamps and every ``*_by`` field are set by the server, and ``extra="forbid"`` refuses a body
that tries to set them (``determined_by`` in a body is a 422, never ignored).

Wording rule: these records are the customer's statements. A view reports what was recorded, by
whom and when; it never says what a system is.

No ``from __future__ import annotations``: FastAPI inspects these models.
"""

from typing import Annotated, Literal

from neurosphere_core.risk import (
    StoredAssessment,
    StoredDetermination,
    StoredSystem,
)
from pydantic import BaseModel, ConfigDict, Field

__all__ = [
    "AnswerBody",
    "AnswerView",
    "AssessmentCreateBody",
    "AssessmentDraftBody",
    "AssessmentList",
    "AssessmentView",
    "DeterminationBody",
    "DeterminationList",
    "DeterminationView",
    "QuestionView",
    "QuestionnaireView",
    "SectionBody",
    "SectionView",
    "SubmitView",
    "SystemBody",
    "SystemDetailView",
    "SystemList",
    "SystemUpdateBody",
    "SystemView",
    "assessment_view",
    "determination_view",
    "system_view",
]

_SLUG = r"^[a-z0-9][a-z0-9._-]{0,63}$"
_QUESTION = r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$"
_MEMBER = r"^(commercial|government):[a-z0-9._-]+:[a-z0-9._-]+:[a-z0-9_]+:[a-z0-9._/=-]+$"
_PERSON = r"^(commercial|government):[a-z0-9._-]{1,128}:entra:person:p-[0-9a-f]{64}$"
_CONTROL = r"^[a-z0-9][a-z0-9._-]{0,95}$"


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SystemUpdateBody(_Body):
    """``PUT .../systems/{id}``: the customer's grouping and statements (full replacement)."""

    display_name: Annotated[str, Field(min_length=1, max_length=128)]
    member_ids: Annotated[
        list[Annotated[str, Field(max_length=512, pattern=_MEMBER)]],
        Field(min_length=1, max_length=64),
    ]
    owner_ids: Annotated[
        list[Annotated[str, Field(max_length=512, pattern=_PERSON)]], Field(max_length=16)
    ] = []
    intended_use: Annotated[str, Field(max_length=2000)] = ""


class SystemBody(SystemUpdateBody):
    """``POST .../systems``: a new draft; ``ai_system_id`` is chosen by the operator."""

    ai_system_id: Annotated[str, Field(pattern=_SLUG)]


class AnswerBody(_Body):
    question_id: Annotated[str, Field(pattern=_QUESTION)]
    answer: Literal["yes", "no", "unknown", "not_applicable"]
    note: Annotated[str, Field(max_length=500)] = ""


class DeterminationBody(_Body):
    """``POST .../determinations``: what the person records. Who and when come from the server."""

    tier: Literal["prohibited", "high", "limited", "minimal", "not_determined"]
    answers: Annotated[list[AnswerBody], Field(max_length=100)]
    questionnaire_id: Annotated[str, Field(pattern=_SLUG)] = "ai-use-v1"
    questionnaire_version: Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,31}$")] = "1"
    framework: Literal["eu_ai_act", "nist_ai_rmf", "iso_42001", "internal"] | None = None


class SectionBody(_Body):
    section_id: Annotated[str, Field(pattern=_QUESTION)]
    narrative: Annotated[str, Field(max_length=8000)] = ""
    control_ids: Annotated[list[Annotated[str, Field(pattern=_CONTROL)]], Field(max_length=32)] = []


class AssessmentCreateBody(_Body):
    template_id: Annotated[str, Field(pattern=_SLUG)] = "impact-v1"
    sections: Annotated[list[SectionBody], Field(max_length=50)] = []


class AssessmentDraftBody(_Body):
    sections: Annotated[list[SectionBody], Field(max_length=50)]


class AnswerView(BaseModel):
    question_id: str
    answer: str
    note: str


class DeterminationView(BaseModel):
    """One recorded determination: the tier a person recorded, by whom, when, on which answers."""

    determination_id: str
    ai_system_id: str
    framework: str
    tier: str
    questionnaire_id: str
    questionnaire_version: str
    answers: list[AnswerView]
    determined_by: str
    determined_at: str


class SystemView(BaseModel):
    ai_system_id: str
    version: int
    domain_id: str
    display_name: str
    member_ids: list[str]
    owner_ids: list[str]
    intended_use: str
    state: Literal["draft", "registered", "retired"]
    current_determination_id: str | None
    created_at: str
    updated_at: str
    etag: str


class SystemDetailView(SystemView):
    current_determination: DeterminationView | None


class SystemList(BaseModel):
    """``available`` is false (with a reason code) when the register is not configured."""

    available: bool
    unavailable_reason: str | None = None
    items: list[SystemDetailView]
    truncated: bool


class DeterminationList(BaseModel):
    items: list[DeterminationView]
    truncated: bool


class SectionView(BaseModel):
    section_id: str
    title: str
    narrative: str
    control_ids: list[str]


class AssessmentView(BaseModel):
    """One assessment version. ``approved`` is a recorded review outcome, not a verdict."""

    assessment_id: str
    ai_system_id: str
    version: int
    status: Literal["draft", "in_review", "approved", "rejected", "superseded"]
    template_id: str
    sections: list[SectionView]
    review_item_id: str | None
    approved_at: str | None
    authored_by: str
    decided_by: str | None
    review_reason: str | None
    created_at: str
    updated_at: str
    etag: str


class AssessmentList(BaseModel):
    items: list[AssessmentView]
    truncated: bool


class SubmitView(BaseModel):
    assessment: AssessmentView
    review_item_id: str


class QuestionView(BaseModel):
    question_id: str
    topic: str
    text: str
    required: bool


class QuestionnaireView(BaseModel):
    template_id: str
    version: str
    framework: str
    title: str
    questions: list[QuestionView]
    tiers: list[str]
    """Tier tokens a person may record (PRP-110 placeholders; the product never picks one)."""


def _quoted(etag: str) -> str:
    return etag if etag.startswith('"') else f'"{etag}"'


def system_view(stored: StoredSystem) -> SystemView:
    s = stored.system
    return SystemView(
        ai_system_id=s.ai_system_id.root,
        version=s.version,
        domain_id=s.domain_id.root,
        display_name=s.display_name.root,
        member_ids=[m.root for m in s.member_ids],
        owner_ids=[o.root for o in s.owner_ids],
        intended_use=s.intended_use,
        state=s.state,
        current_determination_id=s.current_determination_id,
        created_at=s.created_at.root,
        updated_at=s.updated_at.root,
        etag=_quoted(stored.etag),
    )


def determination_view(stored: StoredDetermination) -> DeterminationView:
    d = stored.determination
    return DeterminationView(
        determination_id=d.determination_id.root,
        ai_system_id=d.ai_system_id.root,
        framework=d.framework,
        tier=d.tier,
        questionnaire_id=d.questionnaire_id.root,
        questionnaire_version=d.questionnaire_version,
        answers=[
            AnswerView(question_id=a.question_id, answer=a.answer, note=a.note or "")
            for a in d.answers
        ],
        determined_by=d.determined_by.root,
        determined_at=d.determined_at.root,
    )


def assessment_view(stored: StoredAssessment) -> AssessmentView:
    a = stored.assessment
    return AssessmentView(
        assessment_id=a.assessment_id.root,
        ai_system_id=a.ai_system_id.root,
        version=a.version,
        status=a.status,
        template_id=a.template_id.root,
        sections=[
            SectionView(
                section_id=s.section_id,
                title=s.title,
                narrative=s.narrative,
                control_ids=[c.root for c in s.control_ids],
            )
            for s in a.sections
        ],
        review_item_id=a.review_item_id,
        approved_at=None if a.approved_at is None else a.approved_at.root,
        authored_by=a.authored_by.root,
        decided_by=stored.decided_by,
        review_reason=stored.review_reason,
        created_at=a.created_at.root,
        updated_at=a.updated_at.root,
        etag=_quoted(stored.etag),
    )
