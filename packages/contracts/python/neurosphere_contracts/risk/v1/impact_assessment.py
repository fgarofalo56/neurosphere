# GENERATED - do not edit.
# Source of truth: packages/contracts/schemas/ (JSON Schema 2020-12).
# Regenerate: python packages/contracts/scripts/generate.py
# Drift check: python packages/contracts/scripts/generate.py --check (ADR-0004).
# pyright: reportAssignmentType=false, reportInvalidTypeForm=false

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, RootModel, StrictInt, StrictStr

from ...admin.v1 import common as common_1
from ...audit.v1 import audit_record
from ...catalog.v1 import common


class ControlId(RootModel[StrictStr]):
    root: Annotated[StrictStr, Field(pattern="^[a-z0-9][a-z0-9._-]{0,95}$")]


class ImpactAssessmentSection(BaseModel):
    """
    One assessment section with customer-authored narrative text.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    section_id: Annotated[StrictStr, Field(pattern="^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")]
    title: Annotated[StrictStr, Field(max_length=200, min_length=1)]
    narrative: Annotated[StrictStr, Field(max_length=8000)]
    """
    Customer-authored text, 0 to 8000 characters. Never captured content and never a NeuroSphere verdict.
    """
    control_ids: Annotated[list[ControlId], Field(max_length=32)]
    """
    Control ids the section addresses (the control_id grammar of compliance/v1 Control), at most 32.
    """


class ImpactAssessment(BaseModel):
    """
    A customer-authored impact assessment for one AI system (PRP-110; container impact_assessments, declared by PRP-127). Section narratives are customer-authored text of at most 8000 characters: never captured content and never a NeuroSphere verdict. The narrative member is named narrative, not response, so the ingest body guard is not tripped. Approval is a recorded review outcome, not a statement about the system.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    schema_version: common.SchemaVersion
    assessment_id: common_1.Slug
    ai_system_id: common_1.Slug
    version: Annotated[StrictInt, Field(ge=1)]
    """
    Version of this assessment, incremented on every accepted write.
    """
    status: Literal["draft", "in_review", "approved", "rejected", "superseded"]
    template_id: common_1.Slug
    """
    Template the sections follow.
    """
    sections: Annotated[list[ImpactAssessmentSection], Field(max_length=50)]
    """
    Assessment sections, at most 50.
    """
    review_item_id: Annotated[StrictStr | None, Field(pattern="^[A-Za-z0-9._-]{1,128}$")]
    """
    Review item that decides the assessment; null before review.
    """
    approved_at: common.Timestamp | None
    """
    When the assessment was approved; null until then.
    """
    audit_id: audit_record.Uuid | None
    """
    Audit record of the approval; null until approved.
    """
    cloud: common.Cloud
    customer_id: common.CustomerId
    domain_id: common.DomainId
    authored_by: common_1.PersonId
    """
    Pseudonymous person id of the author.
    """
    created_at: common.Timestamp
    updated_at: common.Timestamp
