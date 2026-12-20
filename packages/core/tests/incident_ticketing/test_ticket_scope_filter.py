"""PRP-133 AC "Scope": entities outside the requester's scope are counted, never named."""

from __future__ import annotations

from neurosphere_core.incidents.ticketing import build_ticket_plan, filter_entities

from .ticket_world import (
    AGENT_A,
    AGENT_HIDDEN,
    DEEP_LINK,
    HOST,
    KEY,
    REPOSITORY,
    REQUESTER,
    only_agent_a,
    open_incident,
)


async def test_hidden_entities_are_counted_not_listed() -> None:
    _, stored = await open_incident()
    plan = await build_ticket_plan(
        stored,
        rule_name=None,
        visible=only_agent_a,
        deep_link=DEEP_LINK,
        requester_id=REQUESTER,
        idempotency_key=KEY,
        host=HOST,
        repository=REPOSITORY,
    )
    assert plan.facts.entity_ids == (AGENT_A,)
    assert plan.facts.entities_hidden == 1
    assert AGENT_HIDDEN not in plan.draft.body
    assert "1 affected entities are outside the requester's scope" in plan.draft.body


async def test_a_lookup_that_raises_hides_the_entity() -> None:
    async def broken(entity_id: str) -> bool:
        if entity_id == AGENT_HIDDEN:
            raise RuntimeError("catalog down")
        return True

    kept, hidden = await filter_entities([AGENT_A, AGENT_HIDDEN], broken)
    assert kept == [AGENT_A] and hidden == 1
