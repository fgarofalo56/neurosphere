# GENERATED - do not edit.
# Source of truth: packages/contracts/schemas/ (JSON Schema 2020-12).
# Regenerate: python packages/contracts/scripts/generate.py
# Drift check: python packages/contracts/scripts/generate.py --check (ADR-0004).
# pyright: reportAssignmentType=false, reportInvalidTypeForm=false

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictStr

from . import common


class LineageEdgeExportEdge(BaseModel):
    """
    One agent-to-data lineage edge to push.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    source_id: Annotated[
        StrictStr,
        Field(
            max_length=512,
            pattern="^(commercial|government):[a-z0-9._-]+:[a-z0-9._-]+:(agent|agent_version):[a-z0-9._/=-]+$",
        ),
    ]
    """
    Canonical ID (canonical_id.schema.json) whose type segment is 'agent' or 'agent_version'.
    """
    target_id: Annotated[
        StrictStr,
        Field(
            max_length=512,
            pattern="^(commercial|government):[a-z0-9._-]+:[a-z0-9._-]+:grounding_source:[a-z0-9._/=-]+$",
        ),
    ]
    """
    Canonical ID (canonical_id.schema.json) whose type segment is 'grounding_source'.
    """
    relation_type: Literal["reads", "writes"]
    external_target_ref: common.ExternalAssetRef
    """
    Reference to the target asset in the customer catalog; a pointer, never fetched.
    """
    status: common.RelationStatus
    """
    How the edge is known in NeuroSphere: asserted, inferred or curated. The customer sees it before approving the push, so an inferred edge is never presented as a fact.
    """
    evidence_ids: Annotated[
        list[common.EvidenceId] | None, Field(max_length=20, validate_default=True)
    ] = []
    """
    Evidence references supporting the edge.
    """


class LineageEdgeExport(BaseModel):
    """
    The proposed diff of a lineage_push action: the agent-to-data lineage edges NeuroSphere would write into a customer's Microsoft Purview or Databricks Unity Catalog (PRP-110). It names edges by canonical id and external reference only, never asset content, and records a proposal, not a write; push-back happens only where a verified API accepts it and only through the shared action executor after confirmation and approval. At most 500 edges per export; the relation is reads or writes.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    schema_version: common.SchemaVersion
    export_id: Annotated[StrictStr, Field(pattern="^[a-z0-9][a-z0-9._-]{0,63}$")]
    """
    Lowercase identifier of this export, unique per customer.
    """
    cloud: common.Cloud
    customer_id: common.CustomerId
    domain_id: common.DomainId
    target_system: Literal["purview", "unity_catalog"]
    """
    Customer catalog the edges are proposed for.
    """
    edges: Annotated[list[LineageEdgeExportEdge], Field(max_length=500, min_length=1)]
    generated_at: common.Timestamp
