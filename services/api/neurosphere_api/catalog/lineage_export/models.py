"""Request and response models of the lineage export routes (PRP-121). API-owned models, not the
``LineageEdgeExport`` contract itself: the contract stays the intent's diff."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

__all__ = [
    "LineageDraftBody",
    "LineageExportPreview",
    "PlannedName",
    "PreviewEdge",
    "PushAvailability",
    "TargetSystem",
]

TargetSystem = Literal["unity_catalog", "purview"]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PushAvailability(_Model):
    """Whether an approved push can be applied in this deployment; ``reason`` when not."""

    system: TargetSystem
    available: bool
    reason: str | None = None


class PreviewEdge(_Model):
    source_id: str
    target_id: str
    relation_type: Literal["reads", "writes"]
    external_target_ref: str
    status: str
    evidence_count: int


class PlannedName(_Model):
    """An object the push would create in the target, by name."""

    kind: Literal["external_metadata", "relationship"]
    name: str


class LineageExportPreview(_Model):
    domain_id: str
    target_system: TargetSystem
    include_inferred: bool
    export_id: str | None
    digest: str | None
    edges: list[PreviewEdge]
    planned: list[PlannedName]
    skipped: dict[str, int]
    truncated: bool
    availability: PushAvailability


class LineageDraftBody(BaseModel):
    """``POST .../drafts``. The export is built server-side from the caller's scope; cloud,
    customer, domain or edge keys in the body are ignored."""

    model_config = ConfigDict(extra="ignore")

    target_system: TargetSystem
    include_inferred: bool = False
    idempotency_key: Annotated[str, Field(pattern=r"^[A-Za-z0-9._:-]{16,128}$")]
    channel: Literal["button", "chat", "rest", "mcp"] = "rest"
