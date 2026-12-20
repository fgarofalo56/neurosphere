"""Build a ticket plan for an incident (PRP-133 items 2 and 4).

Scope filtering happens here: each affected entity is kept only when ``visible(entity_id)`` says
the requester can see it (the API asks the catalog with the requester's own scope); the others
are counted, never named. The guard then scans the operator-written texts and the rendered
ticket; a finding refuses the draft and nothing is planned.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from neurosphere_core.incidents.models import StoredIncident
from neurosphere_core.incidents.ticketing.guard import TicketBodyGuard
from neurosphere_core.incidents.ticketing.intent import TicketPlan
from neurosphere_core.incidents.ticketing.registry import GITHUB_ISSUES
from neurosphere_core.incidents.ticketing.render import facts_for, marker_for, render_ticket

__all__ = ["EntityVisibility", "build_ticket_plan", "filter_entities"]

EntityVisibility = Callable[[str], Awaitable[bool]]


async def filter_entities(
    entity_ids: list[str], visible: EntityVisibility
) -> tuple[list[str], int]:
    """``(visible ids in order, hidden count)``; a lookup that raises hides the entity."""
    kept: list[str] = []
    hidden = 0
    for entity_id in entity_ids:
        try:
            ok = await visible(entity_id)
        except Exception:
            ok = False
        if ok:
            kept.append(entity_id)
        else:
            hidden += 1
    return kept, hidden


async def build_ticket_plan(
    stored: StoredIncident,
    *,
    rule_name: str | None,
    visible: EntityVisibility,
    deep_link: str,
    requester_id: str,
    idempotency_key: str,
    host: str,
    repository: str,
    guard: TicketBodyGuard | None = None,
) -> TicketPlan:
    """The exact ticket for ``stored``; raises ``ticket_body_rejected`` on a guard finding."""
    incident = stored.incident
    checker = guard or TicketBodyGuard()
    # Operator-written texts first: a secret in the incident title or rule name refuses the
    # draft even though the incident title itself is not printed.
    checker.check(
        {
            "/incident/title": incident.title,
            "/alert_rule/name": rule_name,
            "/incident/links": " ".join(link.ref.root for link in incident.links),
        }
    )
    entities, hidden = await filter_entities(
        [entity.root for entity in incident.affected_entity_ids], visible
    )
    facts = facts_for(
        stored,
        rule_name=rule_name,
        visible_entity_ids=entities,
        hidden_entities=hidden,
        deep_link=deep_link,
        marker=marker_for(
            incident.customer_id.root, incident.incident_id.root, requester_id, idempotency_key
        ),
    )
    draft = render_ticket(facts)
    checker.check({"/title": draft.title, "/body": draft.body})
    return TicketPlan(
        system=GITHUB_ISSUES, host=host, repository=repository, draft=draft, facts=facts
    )
