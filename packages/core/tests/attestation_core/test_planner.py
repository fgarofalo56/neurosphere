"""plan_campaign and cycle arithmetic: pure, deterministic, scope-limited (PRP-130 criterion 1)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from neurosphere_core.catalog.attestation import (
    OwnerFact,
    current_cycle,
    cycle_due,
    plan_campaign,
)

from .attestation_basics import (
    CUSTOMER,
    DOMAIN,
    NOW,
    OTHER_DOMAIN,
    agent,
    campaign,
    group_owner,
    person,
    person_owner,
)


def test_one_pending_obligation_per_active_subject_in_the_campaign_domain() -> None:
    facts = [
        agent("a1", (person_owner("o1", "1"),)),
        agent("a2", (group_owner("g1"),)),
        agent("gone", (), active=False),
        agent("elsewhere", (person_owner("o1", "1"),), domain=OTHER_DOMAIN),
    ]
    planned = plan_campaign(campaign(), facts, cycle=1)
    assert [o.subject_id.rsplit(":", 1)[1] for o in planned] == ["a1", "a2"]
    assert {o.status for o in planned} == {"pending"}
    assert all(o.attestation.due_at.root == "2026-12-20T00:00:00Z" for o in planned)
    assert planned[0].meta.owner_person_ids == (person("1"),)
    assert planned[0].meta.curator_attests is False
    assert planned[1].meta.curator_attests is True


def test_planning_is_deterministic_and_ids_include_the_cycle() -> None:
    facts = [agent("a1", (person_owner("o1", "1"),))]
    first = plan_campaign(campaign(), facts, cycle=1)
    again = plan_campaign(campaign(), list(reversed(facts)), cycle=1)
    second_cycle = plan_campaign(campaign(), facts, cycle=2)
    assert first == again
    assert first[0].attestation_id != second_cycle[0].attestation_id
    assert first[0].attestation_id.startswith("att-")


def test_selector_tags_narrow_the_subjects() -> None:
    c = campaign(selector={"tags": ["prod"]})
    facts = [agent("a1", (), tags=("prod",)), agent("a2", (), tags=("dev",)), agent("a3", ())]
    assert [o.subject_id.rsplit(":", 1)[1] for o in plan_campaign(c, facts, cycle=1)] == ["a1"]


def test_owner_campaign_selects_owner_records_only() -> None:
    c = campaign(attestation_kind="owner_recertification")
    owner = f"commercial:{CUSTOMER}:catalog:owner:o1"
    fact = type(agent("x", ()))(
        subject_id=owner,
        subject_type="owner",
        domain_id=DOMAIN,
        active=True,
        tags=(),
        owners=(OwnerFact(owner, "person", person("1"), True),),
    )
    planned = plan_campaign(c, [fact, agent("a1", ())], cycle=1)
    assert [o.subject_id for o in planned] == [owner]
    assert planned[0].meta.owner_person_ids == (person("1"),)


def test_cadence_opens_the_next_cycle_when_the_previous_falls_due() -> None:
    c = campaign(cadence_days=30)
    due1 = datetime(2026, 12, 20, tzinfo=UTC)
    assert current_cycle(c, NOW) == 1
    assert current_cycle(c, due1 - timedelta(seconds=1)) == 1
    assert current_cycle(c, due1) == 2
    assert current_cycle(c, due1 + timedelta(days=30)) == 3
    assert cycle_due(c, 2) == due1 + timedelta(days=30)


def test_a_single_cycle_campaign_never_advances() -> None:
    c = campaign()
    assert current_cycle(c, datetime(2030, 1, 1, tzinfo=UTC)) == 1
