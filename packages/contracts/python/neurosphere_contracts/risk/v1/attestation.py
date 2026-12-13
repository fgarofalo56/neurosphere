# GENERATED - do not edit.
# Source of truth: packages/contracts/schemas/ (JSON Schema 2020-12).
# Regenerate: python packages/contracts/scripts/generate.py
# Drift check: python packages/contracts/scripts/generate.py --check (ADR-0004).
# pyright: reportAssignmentType=false, reportInvalidTypeForm=false

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, RootModel, StrictStr

from ...admin.v1 import common as common_1
from ...catalog.v1 import common


class EvidenceId(RootModel[StrictStr]):
    root: Annotated[StrictStr, Field(pattern="^[A-Za-z0-9._:/=#-]{1,256}$")]


class Attestation(BaseModel):
    """
    One owner's recorded statement about one agent or agent version (PRP-110; written by PRP-130). It records that a named person made a statement on a date, not that the statement is true. campaign_id is an opaque record id: the campaign model stays core-local in PRP-130 because no other consumer reads it over the wire.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    schema_version: common.SchemaVersion
    attestation_id: common_1.Slug
    cloud: common.Cloud
    customer_id: common.CustomerId
    domain_id: common.DomainId
    subject_id: Annotated[
        StrictStr,
        Field(
            max_length=512,
            pattern="^(commercial|government):[a-z0-9._-]+:[a-z0-9._-]+:(agent|agent_version):[a-z0-9._/=-]+$",
        ),
    ]
    """
    Canonical id of the agent or agent version the statement is about.
    """
    attestation_kind: Literal["owner_recertification", "agent_attestation"]
    campaign_id: Annotated[StrictStr | None, Field(pattern="^[A-Za-z0-9._-]{1,128}$")]
    """
    Opaque campaign record id; null for an attestation outside a campaign.
    """
    statement_code: Literal["still_owned", "still_needed", "config_reviewed", "retire_requested"]
    """
    Statement the owner made. Open-ended: readers must tolerate unknown values.
    """
    status: Literal["pending", "attested", "overdue", "waived"]
    due_at: common.Timestamp
    attested_by: common_1.PrincipalId
    """
    Pseudonymous person id of the owner asked to attest.
    """
    attested_at: common.Timestamp | None
    """
    When the statement was made; null until then.
    """
    evidence_ids: Annotated[list[EvidenceId], Field(max_length=50)]
    """
    Opaque ids of evidence the owner cited, at most 50.
    """
