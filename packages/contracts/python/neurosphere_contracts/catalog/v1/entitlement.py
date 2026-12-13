# GENERATED - do not edit.
# Source of truth: packages/contracts/schemas/ (JSON Schema 2020-12).
# Regenerate: python packages/contracts/scripts/generate.py
# Drift check: python packages/contracts/scripts/generate.py --check (ADR-0004).
# pyright: reportAssignmentType=false, reportInvalidTypeForm=false

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, RootModel, StrictStr

from . import common


class RoleDefinitionRef(RootModel[StrictStr]):
    root: Annotated[StrictStr, Field(max_length=1024, min_length=1)] = None
    """
    Reference to the role definition in the source system; null when none.
    """


class ScopeRef(RootModel[StrictStr]):
    root: Annotated[StrictStr, Field(max_length=1024, min_length=1)] = None
    """
    Scope the entitlement applies to (a resource or container reference); null when it is tenant-wide or unknown.
    """


class AccessReason(RootModel[StrictStr]):
    root: Annotated[StrictStr, Field(pattern="^[a-z][a-z0-9_]{0,63}$")] = None
    """
    Machine reason code (snake_case, never free text), for example unmapped_role when an unknown role maps conservatively to admin; null when the mapping is direct.
    """


class Entitlement(BaseModel):
    """
    One entitlement a workload identity holds on a target, carried on an ENTITLED_TO edge (1 to 32 per edge). A fragment: it has no schema_version of its own. It records a role, permission grant, ACL or declared access as observed or declared, never a claim that the identity's access is complete (data-plane permissions inside a data service are mostly out of reach) and never a credential. valid_to is set when a later complete collection run no longer sees the entitlement; access_reason explains a conservative mapping.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    grant_kind: Literal[
        "azure_role_assignment",
        "app_role_assignment",
        "delegated_permission_grant",
        "directory_role",
        "data_plane_acl",
        "declared",
    ]
    """
    How the entitlement is held. Open-ended: readers must tolerate unknown values.
    """
    role_or_permission: Annotated[
        StrictStr, Field(pattern="^[A-Za-z0-9][A-Za-z0-9 ._:/()-]{0,255}$")
    ]
    """
    Role or permission name as the source system states it.
    """
    role_definition_ref: RoleDefinitionRef | None = None
    """
    Reference to the role definition in the source system; null when none.
    """
    scope_ref: ScopeRef | None = None
    """
    Scope the entitlement applies to (a resource or container reference); null when it is tenant-wide or unknown.
    """
    plane: Literal["control", "data"]
    """
    control: manages the resource. data: reads or writes the data inside it.
    """
    access: Literal["read", "write", "admin"]
    source: Literal["entra_graph", "azure_resource_graph", "arm", "declared", "connector"]
    first_observed: common.Timestamp
    last_observed: common.Timestamp
    valid_to: common.Timestamp | None = None
    """
    Set when a later complete run no longer sees the entitlement; null while it is still observed.
    """
    access_reason: AccessReason | None = None
    """
    Machine reason code (snake_case, never free text), for example unmapped_role when an unknown role maps conservatively to admin; null when the mapping is direct.
    """
