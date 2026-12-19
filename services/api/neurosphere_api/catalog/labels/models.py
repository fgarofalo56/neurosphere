"""Request and response models of the customer-label routes (PRP-120 item 5).

Scope never comes from the body: a ``cloud``, ``customer_id`` or ``domain_id`` key is ignored.
Every response says how far the label layer reaches (connected, partial, not connected); none of
them says the data is classified correctly.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

__all__ = [
    "MappingEntryBody",
    "MappingList",
    "MappingPut",
    "MappingView",
    "StatusResponse",
    "SystemStatus",
    "UnmappedLabel",
    "UnmappedList",
]

Category = Literal[
    "pii",
    "phi",
    "cui",
    "pci",
    "financial",
    "biometric",
    "credentials",
    "export_controlled",
    "legal_privileged",
    "other",
]
Classification = Literal["public", "internal", "confidential", "restricted", "unknown"]
LabelKind = Literal["sensitivity_label", "classification", "tag"]
System = Literal["purview", "unity_catalog", "manual"]


class MappingEntryBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label_kind: LabelKind
    label_id: Annotated[str, Field(min_length=1, max_length=256)]
    sensitivity_categories: Annotated[list[Category], Field(min_length=1, max_length=10)]
    classification: Classification | None = None


class MappingPut(BaseModel):
    """The whole mapping document of one domain and system; ``If-Match`` guards a replace."""

    model_config = ConfigDict(extra="ignore")

    system: System
    entries: Annotated[list[MappingEntryBody], Field(max_length=512)]


class MappingView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mapping_id: str
    domain_id: str
    system: System
    version: int
    etag: str
    entries: list[MappingEntryBody]
    updated_at: str | None = None


class MappingList(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[MappingView]


class UnmappedLabel(BaseModel):
    """A customer label seen on assets of the domain that no mapping covers (never guessed)."""

    model_config = ConfigDict(extra="forbid")

    system: str
    label_kind: str
    label_id: str
    label_name: str
    assets: int


class UnmappedList(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[UnmappedLabel]
    #: True when the scan stopped at the server's asset ceiling.
    truncated: bool


class SystemStatus(BaseModel):
    model_config = ConfigDict(extra="forbid")

    system: str
    state: Literal["connected", "partial", "not_connected"]
    reason: str | None
    assets_matched: int
    assets_in_scope: int
    unmapped_labels: int
    last_success: datetime | None
    limitations: list[str]
    end_of_support: str | None


class StatusResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    state: Literal["connected", "partial", "not_connected"]
    systems: list[SystemStatus]
    #: True when the scan stopped at the server's asset ceiling.
    truncated: bool
