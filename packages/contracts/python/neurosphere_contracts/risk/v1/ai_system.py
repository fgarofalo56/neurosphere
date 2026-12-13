# GENERATED - do not edit.
# Source of truth: packages/contracts/schemas/ (JSON Schema 2020-12).
# Regenerate: python packages/contracts/scripts/generate.py
# Drift check: python packages/contracts/scripts/generate.py --check (ADR-0004).
# pyright: reportAssignmentType=false, reportInvalidTypeForm=false

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, RootModel, StrictInt, StrictStr

from ...admin.v1 import common as common_1
from ...catalog.v1 import common


class MemberId(RootModel[StrictStr]):
    root: Annotated[
        StrictStr,
        Field(
            max_length=512,
            pattern="^(commercial|government):[a-z0-9._-]+:[a-z0-9._-]+:(agent|agent_version|model_deployment):[a-z0-9._/=-]+$",
        ),
    ]


class AiSystem(BaseModel):
    """
    A customer-declared AI system in the risk register (PRP-110; container ai_systems, declared by PRP-127): a named group of agents, agent versions and model deployments with an owner and an intended use. The grouping, the owners and the intended use are the customer's own statements; NeuroSphere does not verify them and attaches no verdict to the system.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    schema_version: common.SchemaVersion
    ai_system_id: common_1.Slug
    """
    Lowercase operator-chosen identifier, unique per customer.
    """
    version: Annotated[StrictInt, Field(ge=1)]
    """
    Version of this record, incremented on every accepted write.
    """
    cloud: common.Cloud
    customer_id: common.CustomerId
    domain_id: common.DomainId
    display_name: common_1.DisplayName
    member_ids: Annotated[list[MemberId], Field(max_length=64, min_length=1)]
    """
    Canonical ids of the member agents, agent versions and model deployments (1 to 64).
    """
    owner_ids: Annotated[list[common_1.PrincipalId], Field(max_length=16)]
    """
    Pseudonymous person ids of the owners; never a name, UPN or email address.
    """
    intended_use: Annotated[StrictStr, Field(max_length=2000)]
    """
    Customer-authored statement of the intended use, at most 2000 characters. Never captured content and never a NeuroSphere verdict.
    """
    state: Literal["draft", "registered", "retired"]
    current_determination_id: Annotated[
        StrictStr | None, Field(pattern="^[a-z0-9][a-z0-9._-]{0,63}$")
    ]
    """
    Identifier of the RiskTierDetermination that is current for this system; null before one is recorded.
    """
    created_at: common.Timestamp
    updated_at: common.Timestamp
