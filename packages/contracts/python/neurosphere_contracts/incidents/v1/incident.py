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
from ...policy.v1 import policy_definition
from . import ticket_ref


class IncidentStatus(RootModel[Literal["open", "acknowledged", "mitigated", "resolved", "closed"]]):
    root: Annotated[
        Literal["open", "acknowledged", "mitigated", "resolved", "closed"],
        Field(title="IncidentStatus"),
    ]
    """
    Lifecycle state of an incident. A reopened incident returns to open.
    """


class IncidentLink(BaseModel):
    """
    A link from an incident to one piece of evidence: a kind and an opaque id, never the evidence itself.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    link_kind: Literal[
        "policy_violation",
        "recommendation",
        "interaction_record",
        "audit_record",
        "map_node",
        "action_intent",
        "control",
        "budget",
    ]
    """
    What the ref points at. Open-ended: readers must tolerate unknown values.
    """
    ref: common.EvidenceId


class Incident(BaseModel):
    """
    A group of repeated governance signals that a team owns and closes (PRP-110; container incidents, declared by PRP-127; written by PRP-132). One incident is open per alert rule and subject; a repeat of the signal moves last_signal_at and raises signal_count instead of opening another. An incident carries ids and links only: never captured content, never a prompt or a model output. title is a short label built from a fixed template. subject_id is the canonical id of the grouped subject, or null for a signal with no single subject. An incident opened after an earlier one resolved names it in previous_incident_id.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    schema_version: common.SchemaVersion
    incident_id: common_1.RecordId
    version: Annotated[StrictInt, Field(ge=1)]
    """
    Version of this record, incremented on every accepted write.
    """
    cloud: common.Cloud
    customer_id: common.CustomerId
    domain_id: common.DomainId
    title: Annotated[
        StrictStr,
        Field(max_length=200, min_length=1, pattern="^[^\\u0000-\\u001f\\u007f]+$"),
    ]
    """
    Short label built from a fixed template, 1 to 200 characters, no control characters. Never captured content.
    """
    severity: policy_definition.PolicySeverity
    status: IncidentStatus
    owner_id: common_1.PersonId | None
    """
    Pseudonymous person id of the owner; null while unassigned.
    """
    alert_rule_id: common_1.Slug | None
    """
    Rule that opened the incident; null for an incident opened by hand.
    """
    opened_at: common.Timestamp
    acknowledged_at: common.Timestamp | None
    """
    When the incident was first acknowledged; null before that.
    """
    resolved_at: common.Timestamp | None
    """
    When the incident was last resolved; required once status is resolved or closed.
    """
    links: Annotated[list[IncidentLink], Field(max_length=100)]
    """
    Links to the evidence behind the incident, at most 100. Ids only.
    """
    affected_entity_ids: Annotated[list[common_1.CanonicalId], Field(max_length=100)]
    """
    Canonical ids of the catalog entities the incident affects, at most 100.
    """
    ticket_refs: Annotated[list[ticket_ref.TicketRef], Field(max_length=8)]
    """
    Tickets created for the incident in external trackers, at most 8.
    """
    correlation_id: Annotated[StrictStr, Field(pattern="^[A-Za-z0-9._-]{1,128}$")]
    """
    Correlation id propagated to audit records.
    """
    subject_id: common_1.CanonicalId | None
    """
    Canonical id of the subject the signals are grouped by; null when the signal has no single subject.
    """
    last_signal_at: common.Timestamp
    """
    When the most recent matching signal was seen; equal to opened_at until a repeat.
    """
    signal_count: Annotated[StrictInt, Field(ge=1)]
    """
    Number of signals grouped into this incident, at least 1 (the one that opened it).
    """
    previous_incident_id: common_1.RecordId | None = None
    """
    Incident for the same rule and subject that resolved before this one opened; null otherwise.
    """
