# GENERATED - do not edit.
# Source of truth: packages/contracts/schemas/ (JSON Schema 2020-12).
# Regenerate: python packages/contracts/scripts/generate.py
# Drift check: python packages/contracts/scripts/generate.py --check (ADR-0004).
# pyright: reportAssignmentType=false, reportInvalidTypeForm=false

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from ...admin.v1 import common
from ...catalog.v1 import common as common_1


class RegistrationCheckItem(BaseModel):
    """
    Outcome of one check.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    check: Literal["registered", "approved", "policy_clean", "risk_assessed", "safety_evaluated"]
    """
    Open-ended: readers must tolerate unknown values.
    """
    status: Literal["pass", "fail", "warn", "not_applicable", "unknown"]
    reason_code: common.ReasonCode
    evidence_ref: common.RecordPointer | None = None
    """
    Pointer to the record the check read: a canonical id, an evaluation id written evaluation:<evaluation id>, or an opaque id without a colon; never a URL. Null when none.
    """


class RegistrationCheckResponse(BaseModel):
    """
    Answer to a registration check (PRP-110). result and exit_code are pinned together so a pipeline can gate on the exit code alone: pass is always 0, fail is always 1, and warn is 0 (decided, with a warning) or 2 (could not decide, or an error). Each check carries a reason code and an opaque evidence reference, never free text. The answer reports recorded state at decided_at; it is not a verdict about the system.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    schema_version: common_1.SchemaVersion
    check_id: common.Slug
    result: Literal["pass", "fail", "warn"]
    exit_code: Literal[0, 1, 2]
    """
    0 pass (or a decided warning), 1 fail, 2 unknown or error.
    """
    checks: Annotated[list[RegistrationCheckItem], Field(max_length=16)]
    """
    Individual checks, at most 16.
    """
    decided_at: common_1.Timestamp
