"""Read-only apply-record views shared by ``records`` and its Cosmos twin (PRP-88 item 5 leaf)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class RecordedStep(BaseModel):
    """One step of an apply record, as far as ownership recording needs it."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    name: str
    operation: str
    ownership: str


class RecordedApply(BaseModel):
    """Read-only view of the connector's ``ApplyRecord`` (never written through this model)."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    id: str
    gateway_id: str
    target: str
    plan_digest: str
    status: str
    steps: tuple[RecordedStep, ...] = ()
