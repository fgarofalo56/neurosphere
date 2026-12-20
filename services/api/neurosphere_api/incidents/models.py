"""Bodies and views of the incident and alert-rule routes (PRP-132 item 4).

Views are plain API models, never the ``incidents/v1`` contract classes (reusing those as
response models would add or rename OpenAPI components shared with other areas). Bodies carry
only what the caller may choose (``extra="forbid"``): ids, versions, customer, cloud, owners of a
record and timestamps are the server's. Rule bodies keep loose types on purpose so the rule
validator answers with its specific reason codes (``alert_rule_source_unknown``,
``alert_rule_cooldown_too_short`` ...), not a generic body error.

No ``from __future__ import annotations``: FastAPI inspects these models.
"""

from typing import Annotated, Any

from neurosphere_core.incidents import StoredEntry, StoredIncident, StoredRule
from pydantic import BaseModel, ConfigDict, Field

__all__ = [
    "AssignBody",
    "CommentBody",
    "IncidentDetailView",
    "IncidentList",
    "IncidentView",
    "LinkView",
    "RuleBody",
    "RuleCreateBody",
    "RuleList",
    "RuleView",
    "TicketView",
    "TimelineEntryView",
    "entry_view",
    "incident_view",
    "rule_view",
]

_SLUG = r"^[a-z0-9][a-z0-9._-]{0,63}$"


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AssignBody(_Body):
    owner_id: Annotated[str, Field(min_length=1, max_length=512)]


class CommentBody(_Body):
    """Plain text, never rendered as markup."""

    text: Annotated[str, Field(min_length=1, max_length=2000)]


class RuleBody(_Body):
    display_name: Annotated[str, Field(min_length=1, max_length=128)]
    domain_id: Annotated[str, Field(min_length=1, max_length=512)]
    source: Annotated[str, Field(min_length=1, max_length=64)]
    conditions: dict[str, Any]
    on_match: Annotated[str, Field(min_length=1, max_length=64)]
    enabled: bool = True
    severity: Annotated[str, Field(min_length=1, max_length=16)]
    cooldown_minutes: int = 15


class RuleCreateBody(RuleBody):
    alert_rule_id: Annotated[str, Field(pattern=_SLUG)]


class LinkView(BaseModel):
    link_kind: str
    ref: str


class TicketView(BaseModel):
    system: str
    ticket_key: str
    url: str
    created_at: str


class IncidentView(BaseModel):
    incident_id: str
    version: int
    etag: str
    domain_id: str
    title: str
    severity: str
    status: str
    source: str | None
    owner_id: str | None
    alert_rule_id: str | None
    subject_id: str | None
    opened_at: str
    acknowledged_at: str | None
    resolved_at: str | None
    last_signal_at: str
    signal_count: int
    previous_incident_id: str | None
    links: list[LinkView]
    affected_entity_ids: list[str]
    ticket_refs: list[TicketView]


class TimelineEntryView(BaseModel):
    entry_id: str
    at: str
    entry_kind: str
    actor_id: str | None
    status_from: str | None
    status_to: str | None
    ref: str | None
    repeat_count: int | None
    note: str


class IncidentDetailView(IncidentView):
    timeline: list[TimelineEntryView]


class IncidentList(BaseModel):
    available: bool
    unavailable_reason: str | None = None
    items: list[IncidentView]
    truncated: bool


class RuleView(BaseModel):
    alert_rule_id: str
    version: int
    etag: str
    domain_id: str
    display_name: str
    source: str
    conditions: dict[str, Any]
    on_match: str
    enabled: bool
    severity: str
    cooldown_minutes: int


class RuleList(BaseModel):
    available: bool
    unavailable_reason: str | None = None
    items: list[RuleView]


def _root(value: Any) -> Any:
    return getattr(value, "root", value)


def incident_view(stored: StoredIncident) -> IncidentView:
    i = stored.incident
    return IncidentView(
        incident_id=i.incident_id.root,
        version=i.version,
        etag=stored.etag,
        domain_id=i.domain_id.root,
        title=i.title,
        severity=i.severity.root,
        status=i.status.root,
        source=stored.source,
        owner_id=_root(i.owner_id),
        alert_rule_id=_root(i.alert_rule_id),
        subject_id=_root(i.subject_id),
        opened_at=i.opened_at.root,
        acknowledged_at=_root(i.acknowledged_at),
        resolved_at=_root(i.resolved_at),
        last_signal_at=i.last_signal_at.root,
        signal_count=i.signal_count,
        previous_incident_id=_root(i.previous_incident_id),
        links=[LinkView(link_kind=link.link_kind, ref=link.ref.root) for link in i.links],
        affected_entity_ids=[_root(e) for e in i.affected_entity_ids],
        ticket_refs=[
            TicketView(
                system=t.system,
                ticket_key=t.ticket_key,
                url=str(_root(t.url)),
                created_at=t.created_at.root,
            )
            for t in i.ticket_refs
        ],
    )


def entry_view(stored: StoredEntry) -> TimelineEntryView:
    e = stored.entry
    return TimelineEntryView(
        entry_id=e.entry_id.root,
        at=e.at.root,
        entry_kind=e.entry_kind,
        actor_id=_root(e.actor_id),
        status_from=_root(e.status_from),
        status_to=_root(e.status_to),
        ref=_root(e.ref),
        repeat_count=e.repeat_count,
        note=e.note,
    )


def rule_view(stored: StoredRule) -> RuleView:
    r = stored.rule
    return RuleView(
        alert_rule_id=r.alert_rule_id.root,
        version=r.version,
        etag=stored.etag,
        domain_id=r.domain_id.root,
        display_name=r.display_name.root,
        source=r.source,
        conditions=r.conditions.model_dump(mode="json"),
        on_match=r.on_match,
        enabled=r.enabled,
        severity=r.severity.root,
        cooldown_minutes=r.cooldown_minutes or 15,
    )
