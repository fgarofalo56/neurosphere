"""Request and response models of the edge-assert route (PRP-76 item 3).

The body names two entities and a relation. Scope is never in the body: a cloud or customer inside
an id is compared with the server identity and refused when it differs.
"""

from __future__ import annotations

from typing import Annotated

from neurosphere_contracts.catalog.v1.owned_by import OwnedByRelation
from neurosphere_contracts.catalog.v1.reads import ReadsRelation
from neurosphere_contracts.catalog.v1.writes import WritesRelation
from pydantic import BaseModel, ConfigDict, Field

__all__ = ["EdgeAssertionRequest", "EdgeAssertionResponse"]

EntityIdField = Annotated[str, Field(min_length=1, max_length=512)]


class EdgeAssertionRequest(BaseModel):
    """One declared edge. ``relation_type`` is checked against the allowlist by the service so an
    unknown relation answers a reason-coded 422 (``relation_not_allowed``)."""

    model_config = ConfigDict(extra="forbid")

    relation_type: Annotated[str, Field(min_length=1, max_length=64)]
    source_id: EntityIdField
    target_id: EntityIdField


class EdgeAssertionResponse(BaseModel):
    """The stored edge and whether this call created it (false on an idempotent replay)."""

    model_config = ConfigDict(extra="forbid")

    edge: OwnedByRelation | ReadsRelation | WritesRelation
    created: bool
