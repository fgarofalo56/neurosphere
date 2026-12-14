# GENERATED - do not edit.
# Source of truth: packages/contracts/schemas/ (JSON Schema 2020-12).
# Regenerate: python packages/contracts/scripts/generate.py
# Drift check: python packages/contracts/scripts/generate.py --check (ADR-0004).
# pyright: reportAssignmentType=false, reportInvalidTypeForm=false

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, RootModel, StrictStr

from . import common


class ClientId(RootModel[StrictStr]):
    root: Annotated[
        StrictStr,
        Field(pattern="^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"),
    ] = None
    """
    Application (client) ID, lowercase hyphenated GUID, or null when unknown. An identifier, not a credential.
    """


class ResourceId(RootModel[StrictStr]):
    root: Annotated[
        StrictStr,
        Field(
            max_length=1024,
            min_length=1,
            pattern="^/subscriptions/[A-Za-z0-9._-]{1,128}(/[A-Za-z0-9._()-]{1,256}){0,40}$",
        ),
    ] = None
    """
    Azure resource ID of the identity or of the resource it belongs to; null when it has none.
    """


class WorkloadIdentity(BaseModel):
    """
    Workload identity an agent, tool, service or MCP server runs as (an Entra app registration, service principal or managed identity). It records who the workload is and where the record came from; the access it holds is carried on ENTITLED_TO edges. client_id is an identifier, never a credential: no secret, certificate or token is stored. attributes holds collection state written by the identity connector (PRP-118). Python validators: validate_canonical_id_fullmatch (Python re.search lets '$' match before a trailing newline; the suite re-checks every canonical ID with re.fullmatch), validate_customer_segment_matches (customer segment of every canonical ID equals customer_id), validate_timestamp_order (created_at <= updated_at).
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    schema_version: common.SchemaVersion
    id: Annotated[
        StrictStr,
        Field(
            max_length=512,
            pattern="^(commercial|government):[a-z0-9._-]+:[a-z0-9._-]+:workload_identity:[a-z0-9._/=-]+$",
        ),
    ]
    """
    Stable canonical ID of this entity. Canonical ID (canonical_id.schema.json) whose type segment is 'workload_identity'.
    """
    entity_type: Literal["workload_identity"]
    version: common.EntityVersion
    etag: common.Etag
    lifecycle_status: common.LifecycleStatus
    created_at: common.Timestamp
    updated_at: common.Timestamp
    cloud: common.Cloud
    customer_id: common.CustomerId
    domain_id: common.DomainId
    classification: Annotated[common.Classification | None, Field(validate_default=True)] = (
        "unknown"
    )
    residency_region: common.Token | None = None
    """
    Azure region holding the authoritative copy; null when unknown.
    """
    attributes: common.Attributes | None = None
    display_name: common.DisplayName
    identity_kind: Literal[
        "app_registration",
        "service_principal",
        "managed_identity_system",
        "managed_identity_user",
        "entra_agent_id",
        "other",
    ]
    """
    Kind of identity. Open-ended: readers must tolerate unknown values. entra_agent_id is used only if PRP-118's verification finds a documented API.
    """
    client_id: ClientId | None = None
    """
    Application (client) ID, lowercase hyphenated GUID, or null when unknown. An identifier, not a credential.
    """
    resource_id: ResourceId | None = None
    """
    Azure resource ID of the identity or of the resource it belongs to; null when it has none.
    """
    discovery: Literal["declared", "discovered"]
    """
    declared: stated by an operator or a registered manifest. discovered: found by a connector.
    """
    source_connector_id: common.Token | None = None
    """
    Connector that discovered the identity; null when declared.
    """
    tags: Annotated[common.Tags | None, Field(validate_default=True)] = []
