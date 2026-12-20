"""Incident and alert-rule bindings (PRP-132 item 1): names, reason codes, ids and records.

The records are the PRP-110 contracts (``incidents/v1``): :class:`AlertRule`, :class:`Incident`,
:class:`IncidentTimelineEntry` and :class:`TicketRef`. Stored documents carry the contract record
plus ``id``, ``doc_type`` and a few store-only fields (stripped before validation, see
:mod:`.store`).

Ids are deterministic where a retry must land on the same document:

* the group of one rule and one subject is ``group:<key>`` where ``key`` is a digest of the rule
  id and the subject id (never the subject id itself, which can be long);
* the n-th incident of that group is ``inc-<key>-<n>``, so two workers racing to open it create
  the same document and the loser's create-only write fails;
* timeline entries are ``<incident_id>:<suffix>`` with a suffix fixed by what they record (the
  opening, the n-th repeat, the record version a person's change produced).

Nothing here carries content: signals hold ids, a severity and a time; titles come from a fixed
template that names the source and the rule id only.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Final, Literal

from neurosphere_contracts.incidents.v1.alert_rule import AlertRule
from neurosphere_contracts.incidents.v1.incident import Incident
from neurosphere_contracts.incidents.v1.incident_timeline_entry import IncidentTimelineEntry
from neurosphere_contracts.incidents.v1.ticket_ref import TicketRef

from neurosphere_core.errors import InvalidSchemaError, ValidationIssue

__all__ = [
    "ACTIVE_STATUSES",
    "ALERT_RULE_ENTITY_TYPE",
    "INCIDENT_ENTITY_TYPE",
    "LINK_KINDS",
    "MAX_COMMENT_LENGTH",
    "MAX_REPEAT_ENTRIES",
    "MAX_RULES_PER_CUSTOMER",
    "SCHEMA_VERSION",
    "SEVERITIES",
    "SEVERITY_ORDER",
    "SUPPORTED_SOURCES",
    "AlertRule",
    "AlertSignal",
    "Incident",
    "IncidentTimelineEntry",
    "SignalSourceName",
    "StoredEntry",
    "StoredGroup",
    "StoredIncident",
    "StoredRule",
    "TicketRef",
    "format_ts",
    "group_key",
    "incident_canonical_id",
    "incident_id_for",
    "invalid",
    "max_severity",
    "parse_ts",
    "rule_canonical_id",
    "severity_at_least",
]

SCHEMA_VERSION: Final = "1.0.0"
INCIDENT_ENTITY_TYPE: Final = "incident"
ALERT_RULE_ENTITY_TYPE: Final = "alert_rule"

INCIDENT_DOC_TYPE: Final = "incident"
ENTRY_DOC_TYPE: Final = "incident_timeline_entry"
GROUP_DOC_TYPE: Final = "incident_group"
RULE_DOC_TYPE: Final = "alert_rule"
RULE_STATE_DOC_TYPE: Final = "alert_rule_state"
RULE_CLAIM_DOC_TYPE: Final = "alert_rule_claim"

SignalSourceName = Literal[
    "policy_violation", "budget_threshold", "recommendation", "control_failure"
]
#: The four sources this release evaluates (PRP-132 clarification 1). The contract also names
#: ``capture_failure``; a rule on it is refused (``alert_rule_source_not_supported``).
SUPPORTED_SOURCES: Final[frozenset[str]] = frozenset(
    {"policy_violation", "budget_threshold", "recommendation", "control_failure"}
)
#: The anomaly kinds the recommendation adapter reads (PRP-132 Why).
ANOMALY_KINDS: Final[frozenset[str]] = frozenset(
    {"cost_spike", "latency_degradation", "error_rate_degradation"}
)
LINK_KINDS: Final[frozenset[str]] = frozenset(
    {
        "policy_violation",
        "recommendation",
        "interaction_record",
        "audit_record",
        "map_node",
        "action_intent",
        "control",
        "budget",
    }
)

SEVERITIES: Final = ("low", "medium", "high", "critical")
SEVERITY_ORDER: Final[Mapping[str, int]] = {s: i for i, s in enumerate(SEVERITIES)}
#: Statuses in which an incident groups new signals and accepts a person's changes.
ACTIVE_STATUSES: Final[frozenset[str]] = frozenset({"open", "acknowledged", "mitigated"})

MAX_RULES_PER_CUSTOMER: Final = 200
MAX_COMMENT_LENGTH: Final = 2000
#: Repeats 1..50 each get their own ``signal_repeated`` entry; later repeats update one summary.
MAX_REPEAT_ENTRIES: Final = 50
MAX_LINKS: Final = 100
MAX_AFFECTED: Final = 100
DEFAULT_COOLDOWN_MINUTES: Final = 15

# --- reason codes ----------------------------------------------------------------------------
INCIDENT_NOT_FOUND: Final = "incident_not_found"
RULE_NOT_FOUND: Final = "alert_rule_not_found"
ILLEGAL_TRANSITION: Final = "incident_illegal_transition"
INCIDENT_RESOLVED: Final = "incident_resolved"
#: A reopen of an incident whose (rule, subject) group already moved on to a newer incident.
INCIDENT_SUPERSEDED: Final = "incident_superseded"
INCIDENT_PERMISSION_MISSING: Final = "incident_permission_missing"
ASSIGNEE_NOT_ALLOWED: Final = "incident_assignee_not_allowed"
PERSON_REQUIRED: Final = "incident_person_required"
PRECONDITION_REQUIRED: Final = "precondition_required"
DOCUMENT_EXISTS: Final = "incident_document_exists"
DOCUMENT_MODIFIED: Final = "incident_document_modified"
RULE_LIMIT: Final = "alert_rule_limit_reached"
RULE_EXISTS: Final = "alert_rule_exists"
RULE_INVALID: Final = "alert_rule_invalid"
SOURCE_UNKNOWN: Final = "alert_rule_source_unknown"
SOURCE_NOT_SUPPORTED: Final = "alert_rule_source_not_supported"
ON_MATCH_NOT_SUPPORTED: Final = "alert_rule_on_match_not_supported"
COOLDOWN_TOO_SHORT: Final = "alert_rule_cooldown_too_short"
SCOPE_OUTSIDE_CUSTOMER: Final = "alert_rule_scope_outside_customer"
RULE_DISABLED: Final = "alert_rule_disabled"
RULE_MALFORMED: Final = "alert_rule_malformed"
COMMENT_INVALID: Final = "incident_comment_invalid"
INCIDENT_RECORD_INVALID: Final = "incident_record_invalid"

# --- audit operations ------------------------------------------------------------------------
OP_ACKNOWLEDGE: Final = "incident.acknowledge"
OP_ASSIGN: Final = "incident.assign"
OP_COMMENT: Final = "incident.comment"
OP_RESOLVE: Final = "incident.resolve"
OP_REOPEN: Final = "incident.reopen"
OP_TICKET_LINK: Final = "incident.ticket_linked"
OP_RULE_CREATE: Final = "alert_rule.create"
OP_RULE_UPDATE: Final = "alert_rule.update"
OP_RULE_DISABLE: Final = "alert_rule.disable"


def invalid(reason: str, pointer: str, detail: str) -> InvalidSchemaError:
    error = InvalidSchemaError(detail, reason=reason)
    error.errors = (ValidationIssue(pointer, detail),)
    return error


def format_ts(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_ts(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC)


def severity_at_least(severity: str, minimum: str) -> bool:
    if severity not in SEVERITY_ORDER or minimum not in SEVERITY_ORDER:
        return False
    return SEVERITY_ORDER[severity] >= SEVERITY_ORDER[minimum]


def max_severity(*values: str) -> str:
    known = [v for v in values if v in SEVERITY_ORDER]
    return max(known, key=lambda v: SEVERITY_ORDER[v]) if known else "medium"


def group_key(alert_rule_id: str, subject_id: str | None) -> str:
    """24 hex characters naming one (rule, subject) group; ``None`` is its own subject."""
    raw = f"{alert_rule_id}\n{subject_id or ''}".encode()
    return hashlib.sha256(raw).hexdigest()[:24]


def incident_id_for(key: str, sequence: int) -> str:
    return f"inc-{key}-{sequence}"


def incident_canonical_id(cloud: str, customer_id: str, incident_id: str) -> str:
    return f"{cloud}:{customer_id}:neurosphere:incident:{incident_id}"


def rule_canonical_id(cloud: str, customer_id: str, alert_rule_id: str) -> str:
    return f"{cloud}:{customer_id}:neurosphere:alert_rule:{alert_rule_id}"


@dataclass(frozen=True, slots=True)
class AlertSignal:
    """One bounded signal from a source: ids, a severity hint and a time. Never content.

    ``evidence`` is ``(link_kind, ref)`` pairs (opaque ids). ``dedup_key`` names the signal
    occurrence (for example a violation id and its last-seen time), so the evaluator never counts
    the same occurrence twice.
    """

    source: str
    cloud: str
    customer_id: str
    domain_id: str
    subject_id: str | None
    severity: str
    observed_at: datetime
    dedup_key: str
    evidence: tuple[tuple[str, str], ...] = ()
    affected_entity_ids: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class StoredRule:
    rule: AlertRule
    etag: str


@dataclass(frozen=True, slots=True)
class StoredIncident:
    """An incident, its ETag and the store-only evaluation fields."""

    incident: Incident
    etag: str
    #: ``True`` once ``incident.opened`` was published (a crash before it re-publishes).
    opened_notified: bool = True
    #: ``reporting`` while the source still reports the subject, ``cleared`` after it stopped.
    signal_state: str = "reporting"
    #: Dedup keys of the most recent signals already counted (bounded).
    seen_keys: tuple[str, ...] = field(default=())
    #: The signal source of the rule that opened it (store-only, for the list filter).
    source: str | None = None


@dataclass(frozen=True, slots=True)
class StoredEntry:
    entry: IncidentTimelineEntry
    etag: str


@dataclass(frozen=True, slots=True)
class StoredGroup:
    """The (rule, subject) group: which incident is current and its sequence number."""

    key: str
    customer_id: str
    domain_id: str
    alert_rule_id: str
    subject_id: str | None
    sequence: int
    incident_id: str
    etag: str
