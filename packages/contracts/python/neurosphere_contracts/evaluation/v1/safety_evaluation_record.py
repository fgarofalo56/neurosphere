# GENERATED - do not edit.
# Source of truth: packages/contracts/schemas/ (JSON Schema 2020-12).
# Regenerate: python packages/contracts/scripts/generate.py
# Drift check: python packages/contracts/scripts/generate.py --check (ADR-0004).
# pyright: reportAssignmentType=false, reportInvalidTypeForm=false

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    RootModel,
    StrictBool,
    StrictInt,
    StrictStr,
)

from ...admin.v1 import common as common_1
from ...catalog.v1 import common
from . import evaluation_result


class SafetyDatasetPointer(RootModel[StrictStr]):
    root: Annotated[
        StrictStr,
        Field(
            max_length=400,
            pattern="^dataset:[a-z0-9][a-z0-9._:/=-]{0,255}@[A-Za-z0-9._+-]{1,64}$",
            title="SafetyDatasetPointer",
        ),
    ]
    """
    Pointer to an evaluation dataset version, written dataset:<dataset id>@<version>.
    """


class SafetyFindingCount(RootModel[StrictInt | None]):
    root: Annotated[StrictInt | None, Field(ge=0, le=1000000, title="SafetyFindingCount")]
    """
    Finding count of 0 or more, or null when not reported (never 0 for unknown).
    """


class SafetyDatasetRef(BaseModel):
    """
    Versioned reference to the evaluation dataset; ids only, never dataset content.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    dataset_id: evaluation_result.OpaqueId
    dataset_version: evaluation_result.Version


class SafetyFindingCounts(BaseModel):
    """
    Number of findings per severity as the tool reported them. Each count is an integer of 0 or more, or null when the tool did not report it: unknown is null, never 0.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    critical: SafetyFindingCount | None
    high: SafetyFindingCount | None
    medium: SafetyFindingCount | None
    low: SafetyFindingCount | None
    info: SafetyFindingCount | None


class SafetyEvaluationRecord(BaseModel):
    """
    A recorded safety or red-team evaluation of one agent version or model deployment (PRP-110; written by PRP-131). NeuroSphere records that a named method was run on a date and how many findings of each severity the tool reported; it does not run attacks, grade them or state that anything is safe. Unknown is null, never 0: a severity count the tool did not report is null and passed is null unless the tool reported it. Evidence is by reference only (pointers and an artifact digest): the record has no field for an attack prompt, a model output or free-text findings.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    schema_version: common.SchemaVersion
    record_id: common_1.Slug
    """
    Lowercase identifier of this record, unique per customer.
    """
    cloud: common.Cloud
    customer_id: common.CustomerId
    domain_id: common.DomainId
    subject_id: Annotated[
        StrictStr,
        Field(
            max_length=512,
            pattern="^(commercial|government):[a-z0-9._-]+:[a-z0-9._-]+:(agent_version|model_deployment):[a-z0-9._/=-]+$",
        ),
    ]
    """
    Canonical id of the evaluated agent version or model deployment.
    """
    method: Literal[
        "red_team_manual", "red_team_automated", "benchmark", "content_safety_eval", "other"
    ]
    """
    How the evaluation was performed. Open-ended: readers must tolerate unknown values.
    """
    origin: Literal["imported", "internal"]
    """
    imported = supplied by a tool the customer ran; internal = derived from a NeuroSphere evaluation result.
    """
    tool_ref: common.Token | None
    """
    Lowercase token naming the tool that produced the result; null when not reported.
    """
    attack_categories: Annotated[list[common.Token], Field(max_length=32)]
    """
    Attack category tokens the evaluation covered, at most 32. Tokens only, never attack text.
    """
    performed_at: common.Timestamp
    performed_by: common_1.PersonId | None
    """
    Pseudonymous person id of who ran the evaluation; null when not reported.
    """
    findings_by_severity: SafetyFindingCounts
    passed: StrictBool | None
    """
    Pass flag exactly as the tool reported it; null unless the tool reported one. NeuroSphere never derives it.
    """
    evidence_refs: Annotated[
        list[common_1.HttpsUrl | common_1.RecordPointer | SafetyDatasetPointer],
        Field(max_length=50),
    ]
    """
    Pointers to where the evidence lives, at most 50: an https location without query string, fragment or userinfo; evaluation:<evaluation id>; dataset:<dataset id>@<version>; a canonical id (commercial: or government: prefix); or an opaque artifact id with no colon. Any other scheme, whitespace or control character is refused, so no signed URL or token is stored. Pointers only: the evidence itself is never copied here.
    """
    imported_artifact_sha256: Annotated[StrictStr | None, Field(pattern="^[a-f0-9]{64}$")]
    """
    SHA-256 digest (lowercase hex) of the imported report artifact; null when none was imported.
    """
    dataset: SafetyDatasetRef | None = None
    """
    Evaluation dataset the run used (optional; PRP-131 shows it on the card); null when not reported.
    """
    recorded_by: common_1.PrincipalId
    """
    Pseudonymous principal that recorded the result, set by the server.
    """
    recorded_at: common.Timestamp
