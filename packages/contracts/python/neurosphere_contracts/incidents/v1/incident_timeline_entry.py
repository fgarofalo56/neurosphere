# GENERATED - do not edit.
# Source of truth: packages/contracts/schemas/ (JSON Schema 2020-12).
# Regenerate: python packages/contracts/scripts/generate.py
# Drift check: python packages/contracts/scripts/generate.py --check (ADR-0004).
# pyright: reportAssignmentType=false, reportInvalidTypeForm=false

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr

from ...admin.v1 import common as common_1
from ...catalog.v1 import common
from . import incident


class IncidentTimelineEntry(BaseModel):
    """
    One append-only entry in an incident's timeline (PRP-110; written by PRP-132). Entries carry ids, a kind and, for a person's comment, bounded customer-authored text in note; never captured content. signal_repeated records a repeat of the grouped signal (repeat_count is the running count once repeats are summarised, null otherwise) and signal_cleared records that the source stopped reporting it; neither resolves the incident, a person does. cloud, customer_id and domain_id repeat the incident's partition so the entry can be scope-filtered on its own.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    schema_version: common.SchemaVersion
    entry_id: common_1.RecordId
    incident_id: common_1.RecordId
    at: common.Timestamp
    entry_kind: Literal[
        "opened",
        "status_changed",
        "linked",
        "owner_changed",
        "note",
        "ticket_created",
        "notification_sent",
        "action_proposed",
        "action_executed",
        "signal_repeated",
        "signal_cleared",
    ]
    """
    What happened. Open-ended: readers must tolerate unknown values.
    """
    cloud: common.Cloud
    customer_id: common.CustomerId
    domain_id: common.DomainId
    repeat_count: Annotated[StrictInt | None, Field(ge=1)]
    """
    Running number of repeats this entry summarises (1 or more); null unless entry_kind is signal_repeated.
    """
    actor_id: common_1.PrincipalId | None
    """
    Pseudonymous principal that caused the entry; null for a worker.
    """
    status_from: incident.IncidentStatus | None
    """
    Status before the change; set for status_changed, null otherwise.
    """
    status_to: incident.IncidentStatus | None
    """
    Status after the change; set for status_changed, null otherwise.
    """
    ref: common.EvidenceId | None
    """
    Opaque id of the thing the entry is about (a linked record, a ticket key, an intent id); null when there is none.
    """
    note: Annotated[StrictStr, Field(max_length=2000)]
    """
    Plain-text comment written by a person, 0 to 2000 characters (empty for system entries). Customer-authored text, never captured content and never a NeuroSphere verdict; never rendered as markup.
    """
