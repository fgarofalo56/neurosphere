"""PRP-133 AC "Ticket template": fixed template over ids and links only."""

from __future__ import annotations

import pytest
from neurosphere_core.incidents import StoredIncident, with_changes
from neurosphere_core.incidents.ticketing import (
    MARKER_LINE_PREFIX,
    MAX_ENTITIES,
    build_ticket_plan,
    marker_for,
    render_ticket,
    rollback_comment,
)
from pydantic import ValidationError

from .ticket_world import (
    AGENT_A,
    DEEP_LINK,
    HOST,
    KEY,
    REPOSITORY,
    REQUESTER,
    only_agent_a,
    open_incident,
    principal_id,
)


async def _plan(stored: StoredIncident, rule_name: str | None = "Critical violations"):
    return await build_ticket_plan(
        stored,
        rule_name=rule_name,
        visible=only_agent_a,
        deep_link=DEEP_LINK,
        requester_id=REQUESTER,
        idempotency_key=KEY,
        host=HOST,
        repository=REPOSITORY,
    )


async def test_title_and_body_hold_only_template_fields() -> None:
    _, stored = await open_incident()
    plan = await _plan(stored)
    incident = stored.incident
    assert plan.draft.title == (
        f"[NeuroSphere] high incident {incident.incident_id.root}: Critical violations"
    )
    body = plan.draft.body
    for expected in (
        f"NeuroSphere incident {incident.incident_id.root}",
        "Severity: high",
        "Status: open",
        f"Domain: {incident.domain_id.root}",
        "Alert rule: violations (Critical violations)",
        "- policy_violation: violation-v1",
        f"- {AGENT_A}",
        f"Open in NeuroSphere: {DEEP_LINK}",
        f"{MARKER_LINE_PREFIX}{plan.marker}",
    ):
        assert expected in body
    # The incident title is operator-facing text and is not printed; no labels are sent.
    assert incident.title not in body
    assert plan.draft.labels == ()


async def test_rendering_is_deterministic_and_marker_depends_on_the_request() -> None:
    _, stored = await open_incident()
    first, second = await _plan(stored), await _plan(stored)
    assert first.draft == second.draft
    assert render_ticket(first.facts) == first.draft
    incident_id = stored.incident.incident_id.root
    assert marker_for("acme", incident_id, REQUESTER, KEY) == first.marker
    assert marker_for("acme", incident_id, REQUESTER, "another-key") != first.marker
    # Idempotency is per (principal, key): another principal reusing the key gets its own
    # marker, so its intent can never adopt, link or roll back this intent's issue.
    other_person = "commercial:acme:entra:person:p-" + "b" * 64
    assert marker_for("acme", incident_id, other_person, KEY) != first.marker
    assert first.marker.startswith("nsticket") and len(first.marker) == 40


async def test_timeline_comments_never_reach_the_ticket() -> None:
    # The template has no field for a note: a comment on the incident cannot be rendered.
    _, stored = await open_incident()
    plan = await _plan(stored)
    assert "note" not in plan.facts.model_dump()
    assert set(plan.facts.model_dump()) == {
        "template_version",
        "incident_id",
        "incident_canonical_id",
        "domain_id",
        "severity",
        "status",
        "alert_rule_id",
        "alert_rule_name",
        "owner_id",
        "links",
        "links_omitted",
        "entity_ids",
        "entities_omitted",
        "entities_hidden",
        "deep_link",
        "marker",
    }


async def test_owner_is_printed_as_the_pseudonymous_id_only() -> None:
    _, stored = await open_incident()
    owned = StoredIncident(
        incident=with_changes(stored.incident, owner_id=principal_id("d")), etag=stored.etag
    )
    plan = await _plan(owned)
    assert f"Owner (pseudonymous id): {principal_id('d')}" in plan.draft.body


async def test_long_entity_lists_are_cut_with_an_and_more_line() -> None:
    _, stored = await open_incident()
    many = [f"commercial:acme:foundry:agent:bot-{i:03d}" for i in range(MAX_ENTITIES + 7)]
    wide = StoredIncident(
        incident=with_changes(stored.incident, affected_entity_ids=many), etag=stored.etag
    )

    async def everything(_: str) -> bool:
        return True

    plan = await build_ticket_plan(
        wide,
        rule_name=None,
        visible=everything,
        deep_link=DEEP_LINK,
        requester_id=REQUESTER,
        idempotency_key=KEY,
        host=HOST,
        repository=REPOSITORY,
    )
    assert len(plan.facts.entity_ids) == MAX_ENTITIES
    assert "- and 7 more" in plan.draft.body
    assert plan.draft.title.endswith(stored.incident.incident_id.root)


def test_rule_names_with_markup_are_refused_by_the_facts_grammar() -> None:
    from neurosphere_core.incidents.ticketing import TicketFacts

    with pytest.raises(ValidationError):
        TicketFacts(
            incident_id="inc-1",
            incident_canonical_id="commercial:acme:neurosphere:incident:inc-1",
            domain_id="commercial:acme:catalog:domain:a",
            severity="high",
            status="open",
            alert_rule_name="<img src=x>",
            deep_link=DEEP_LINK,
            marker="nsticket" + "0" * 32,
        )


def test_rollback_comment_says_closed_not_deleted() -> None:
    text = rollback_comment("nsticket" + "a" * 32)
    assert "created in error" in text and "closed, not deleted" in text
