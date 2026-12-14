# GENERATED - do not edit.
# Source of truth: packages/contracts/schemas/ (JSON Schema 2020-12).
# Regenerate: python packages/contracts/scripts/generate.py
# Drift check: python packages/contracts/scripts/generate.py --check (ADR-0004).
# pyright: reportAssignmentType=false, reportInvalidTypeForm=false

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictStr

from ...admin.v1 import common
from ...catalog.v1 import common as common_1


class SystemCardField(BaseModel):
    """
    One card field with its provenance.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    field_id: Annotated[StrictStr, Field(pattern="^[a-z][a-z0-9_.-]{0,63}$")]
    value: Annotated[StrictStr | None, Field(max_length=2000)]
    """
    Field text, 0 to 2000 characters, or null when not recorded. Recorded metadata only, never captured content.
    """
    source_kind: Literal[
        "catalog", "evaluation", "safety_evaluation", "policy", "risk", "not_recorded"
    ]
    source_ref: common.RecordPointer | None = None
    """
    Pointer to the source record: a canonical id, an evaluation id written evaluation:<evaluation id>, or an opaque id without a colon; never a URL. Null only when source_kind is not_recorded.
    """


class SystemCard(BaseModel):
    """
    A generated agent or model card (PRP-110; written by PRP-131). Every field names where its value came from; a value that was not recorded is null with source_kind not_recorded, never an invented default. The card describes what is recorded in NeuroSphere and states no verdict. scope_note is a reason code set when a source was outside the reader's scope, so the card is incomplete for that reader.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    schema_version: common_1.SchemaVersion
    card_id: common.Slug
    card_kind: Literal["agent_card", "model_card"]
    subject_id: Annotated[
        StrictStr,
        Field(
            max_length=512,
            pattern="^(commercial|government):[a-z0-9._-]+:[a-z0-9._-]+:(agent|agent_version|model_deployment):[a-z0-9._/=-]+$",
        ),
    ]
    """
    Canonical id of the agent, agent version or model deployment the card describes.
    """
    generated_at: common_1.Timestamp
    fields: Annotated[list[SystemCardField], Field(max_length=100)]
    """
    Card fields, at most 100.
    """
    export_sha256: Annotated[StrictStr, Field(pattern="^[a-f0-9]{64}$")]
    """
    SHA-256 digest of the exported card document, lowercase hex.
    """
    scope_note: common.ReasonCode | None = None
    """
    Reason code set when a source was outside the reader's scope; null otherwise.
    """
