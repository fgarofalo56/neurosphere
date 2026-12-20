"""Fixed ticket template for an incident (PRP-133 item 2).

A ticket carries ids and links only. :class:`TicketFacts` is the closed set of values the template
may print: the incident id, severity, status and domain, the alert rule id and name, link kinds
and refs, affected entity canonical ids (already filtered by the requester's scope), the
pseudonymous owner id, the NeuroSphere deep link and the idempotency marker. There is no field
for free text: timeline comments, captured content and person names cannot reach a ticket.

:func:`render_ticket` is a pure function of the facts, so the connector can re-render the
approved facts and refuse any diff whose title or body differs by a byte (the hash binds the
facts, the title and the body together; nothing is re-rendered from newer incident data).

The draft intent id cannot be printed: the intent is created from the rendered diff. The marker
(``nsticket`` + 32 hex characters, derived from the customer, incident and idempotency key) is the
id that ties the issue to its intent, and it is a visible line in the body so a best-effort
``in:body`` search can find it (docs/connectors/verification/github-issues.md).
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from typing import Annotated, Final, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from neurosphere_core.incidents.models import StoredIncident, incident_canonical_id

__all__ = [
    "MARKER_LINE_PREFIX",
    "MAX_ENTITIES",
    "MAX_LINKS",
    "TEMPLATE_VERSION",
    "TicketDraft",
    "TicketFacts",
    "TicketLinkFact",
    "facts_for",
    "marker_for",
    "render_ticket",
    "rollback_comment",
]

TEMPLATE_VERSION: Final = "1"
MAX_LINKS: Final = 25
MAX_ENTITIES: Final = 25
MARKER_LINE_PREFIX: Final = "NeuroSphere ticket marker: "

_Id = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9._:-]{1,128}$")]
#: The catalog canonical id grammar (catalog/v1 canonical_id), at most 512 characters.
_Canonical = Annotated[
    str,
    StringConstraints(
        max_length=512,
        pattern=r"^(commercial|government):[a-z0-9._-]+:[a-z0-9._-]+:[a-z0-9._-]+:[a-z0-9._/=-]+$",
    ),
]
#: The catalog/v1 EvidenceId grammar.
_Ref = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/=-]{0,255}$")]
_Slug = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9._-]{0,63}$")]
_Marker = Annotated[str, StringConstraints(pattern=r"^nsticket[0-9a-f]{32}$")]
_Person = Annotated[
    str,
    StringConstraints(
        max_length=512,
        pattern=r"^(commercial|government):[a-z0-9._-]+:[a-z0-9._-]+:person:[a-z0-9._/=-]+$",
    ),
]
#: A console link: an optional ``https://host[:port]`` origin (no userinfo), a path and an
#: optional query of id characters only (``?incident_id=...``); no fragment.
_DeepLink = Annotated[
    str,
    StringConstraints(
        pattern=(
            r"^(https://[a-z0-9.-]{1,253}(:[0-9]{1,5})?)?/[A-Za-z0-9._/:-]{0,200}"
            r"(\?[A-Za-z0-9._:=&%-]{1,400})?$"
        )
    ),
]
#: Printable text without control characters or markdown/HTML structure characters.
_RuleName = Annotated[str, StringConstraints(pattern=r"^[^\x00-\x1f\x7f<>`\[\]]{1,200}$")]


class _Frozen(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class TicketLinkFact(_Frozen):
    kind: _Slug
    ref: _Ref


class TicketFacts(_Frozen):
    """Everything a ticket may say. Nothing else is printed."""

    template_version: Literal["1"] = TEMPLATE_VERSION
    incident_id: _Id
    incident_canonical_id: _Canonical
    domain_id: _Canonical
    severity: Literal["low", "medium", "high", "critical"]
    status: Literal["open", "acknowledged", "mitigated", "resolved", "closed"]
    alert_rule_id: _Slug | None = None
    alert_rule_name: _RuleName | None = None
    owner_id: _Person | None = None
    links: tuple[TicketLinkFact, ...] = Field(default=(), max_length=MAX_LINKS)
    links_omitted: int = Field(default=0, ge=0)
    entity_ids: tuple[_Canonical, ...] = Field(default=(), max_length=MAX_ENTITIES)
    entities_omitted: int = Field(default=0, ge=0)
    entities_hidden: int = Field(default=0, ge=0)
    deep_link: _DeepLink
    marker: _Marker


class TicketDraft(_Frozen):
    """The exact ticket: what the approver sees and what the connector sends."""

    title: str
    body: str
    labels: tuple[str, ...] = ()


def marker_for(customer_id: str, incident_id: str, requester_id: str, idempotency_key: str) -> str:
    """Deterministic marker for one requested ticket (same request, same marker).

    The requester is part of it because the action service scopes idempotency per
    (principal, key): without it, a second principal reusing another's key would get a new
    intent with the same marker and adopt, link or roll back the first intent's issue.
    """
    digest = hashlib.sha256(
        "\n".join(("ns-ticket-v2", customer_id, incident_id, requester_id, idempotency_key)).encode(
            "utf-8"
        )
    ).hexdigest()
    return "nsticket" + digest[:32]


def facts_for(
    stored: StoredIncident,
    *,
    rule_name: str | None,
    visible_entity_ids: Sequence[str],
    hidden_entities: int,
    deep_link: str,
    marker: str,
) -> TicketFacts:
    """Facts from a stored incident. ``visible_entity_ids`` are already scope-filtered."""
    incident = stored.incident
    links = [TicketLinkFact(kind=link.link_kind, ref=link.ref.root) for link in incident.links]
    entities = list(visible_entity_ids)
    return TicketFacts(
        incident_id=incident.incident_id.root,
        incident_canonical_id=incident_canonical_id(
            incident.cloud.root, incident.customer_id.root, incident.incident_id.root
        ),
        domain_id=incident.domain_id.root,
        severity=incident.severity.root,
        status=incident.status.root,
        alert_rule_id=incident.alert_rule_id.root if incident.alert_rule_id is not None else None,
        alert_rule_name=rule_name,
        owner_id=incident.owner_id.root if incident.owner_id is not None else None,
        links=tuple(links[:MAX_LINKS]),
        links_omitted=max(0, len(links) - MAX_LINKS),
        entity_ids=tuple(entities[:MAX_ENTITIES]),
        entities_omitted=max(0, len(entities) - MAX_ENTITIES),
        entities_hidden=hidden_entities,
        deep_link=deep_link,
        marker=marker,
    )


def render_ticket(facts: TicketFacts) -> TicketDraft:
    """Title and body from the fixed template (pure; same facts, same bytes)."""
    title = f"[NeuroSphere] {facts.severity} incident {facts.incident_id}"
    if facts.alert_rule_name is not None:
        title += f": {facts.alert_rule_name}"
    lines = [
        f"NeuroSphere incident {facts.incident_id}",
        "",
        f"Incident: {facts.incident_canonical_id}",
        f"Severity: {facts.severity}",
        f"Status: {facts.status}",
        f"Domain: {facts.domain_id}",
    ]
    if facts.alert_rule_id is not None:
        name = f" ({facts.alert_rule_name})" if facts.alert_rule_name is not None else ""
        lines.append(f"Alert rule: {facts.alert_rule_id}{name}")
    if facts.owner_id is not None:
        lines.append(f"Owner (pseudonymous id): {facts.owner_id}")
    lines += ["", "Linked evidence:"]
    lines += [f"- {link.kind}: {link.ref}" for link in facts.links] or ["- none"]
    if facts.links_omitted:
        lines.append(f"- and {facts.links_omitted} more")
    lines += ["", "Affected entities:"]
    lines += [f"- {entity}" for entity in facts.entity_ids] or ["- none listed"]
    if facts.entities_omitted:
        lines.append(f"- and {facts.entities_omitted} more")
    if facts.entities_hidden:
        lines.append(
            f"{facts.entities_hidden} affected entities are outside the requester's scope "
            "and are not listed."
        )
    lines += [
        "",
        f"Open in NeuroSphere: {facts.deep_link}",
        "",
        "This issue holds ids and links only. It was created by a NeuroSphere action that a "
        "second person approved.",
        f"{MARKER_LINE_PREFIX}{facts.marker}",
    ]
    return TicketDraft(title=title, body="\n".join(lines) + "\n", labels=())


def rollback_comment(marker: str) -> str:
    """The comment written when an undo closes the issue (a ticket is never deleted)."""
    return (
        "Closed by NeuroSphere: this issue was created in error and its action was rolled "
        f"back. The issue is closed, not deleted.\n{MARKER_LINE_PREFIX}{marker}\n"
    )
