"""PRP-131 item 3: every source is read with the caller's scope; hidden facts leave no trace."""

from __future__ import annotations

from neurosphere_contracts.risk.v1.ai_system import AiSystem
from neurosphere_core.cards import SCOPE_LIMITED

from .cards_world import (
    CUSTOMER,
    DEPLOYMENT,
    DOMAIN_A,
    DOMAIN_B,
    HIDDEN_TOOL,
    OUTSIDER,
    STEWARD,
    VERSION,
    VIEWER,
    add_risk,
    add_safety,
    build_world,
    evaluation_result,
)


async def _hash(world: object, scope: object = VIEWER, subject: str = VERSION) -> str:
    card = await world.builder.build(scope, DOMAIN_A, subject)  # type: ignore[attr-defined]
    assert card is not None
    return card.export_sha256


async def test_a_linked_entity_the_reader_cannot_see_is_not_listed_and_not_hashed() -> None:
    with_hidden = await build_world(hidden=True)
    without = await build_world(hidden=False)
    card = await with_hidden.builder.build(VIEWER, DOMAIN_A, VERSION)
    assert card is not None
    tools = {f.field_id: f for f in card.fields}["tools"]
    assert HIDDEN_TOOL not in (tools.value or "")
    assert await _hash(with_hidden) == await _hash(without)
    # A reader who can see it gets it, and the hash moves for that reader only.
    seen = await with_hidden.builder.build(STEWARD, DOMAIN_A, VERSION)
    assert seen is not None
    assert HIDDEN_TOOL in ({f.field_id: f for f in seen.fields}["tools"].value or "")


async def test_facts_recorded_in_another_domain_leave_the_card_and_its_hash_unchanged() -> None:
    world = await build_world()
    baseline = await _hash(world)
    # An evaluation and a safety record about the same subject, filed in a domain the viewer
    # does not hold.
    await world.evaluations.put_result(
        evaluation_result(evaluation_id="eval:other-domain", domain_id=DOMAIN_B)
    )
    await add_safety(world, domain_id=DOMAIN_B)
    # A risk system in the other domain that lists the subject.
    await world.risk_stores.systems.create(
        AiSystem.model_validate(
            {
                "schema_version": "1.0.0",
                "ai_system_id": "elsewhere",
                "version": 1,
                "cloud": "commercial",
                "customer_id": CUSTOMER,
                "domain_id": DOMAIN_B,
                "display_name": "Elsewhere",
                "member_ids": [VERSION],
                "owner_ids": [],
                "intended_use": "x",
                "state": "registered",
                "current_determination_id": None,
                "created_at": "2026-11-01T00:00:00Z",
                "updated_at": "2026-11-01T00:00:00Z",
            }
        )
    )
    assert await _hash(world) == baseline
    card = await world.builder.build(VIEWER, DOMAIN_A, VERSION)
    assert card is not None
    by_id = {f.field_id: f for f in card.fields}
    for field_id in ("eval_groundedness", "safety_evaluation", "intended_use", "risk_tier"):
        assert by_id[field_id].source_kind == "not_recorded"
    assert card.scope_note is None  # nothing is hidden by permission, only absent from this domain


async def test_a_reader_without_risk_read_gets_a_scope_note_and_no_trace_of_the_record() -> None:
    present = await build_world()
    await add_risk(present)
    absent = await build_world()
    for world in (present, absent):
        world.denied.add("risk.read")
    one = await present.builder.build(VIEWER, DOMAIN_A, VERSION)
    two = await absent.builder.build(VIEWER, DOMAIN_A, VERSION)
    assert one is not None and two is not None
    assert one.scope_note is not None and one.scope_note.root == SCOPE_LIMITED
    assert two.scope_note is not None and two.scope_note.root == SCOPE_LIMITED
    assert one.export_sha256 == two.export_sha256
    assert {f.field_id: f.source_kind for f in one.fields}["risk_tier"] == "not_recorded"
    assert one.fields == two.fields


async def test_a_reader_without_policy_read_is_counted_nothing_and_told_so() -> None:
    world = await build_world()
    world.violations.count = 7
    world.denied.add("govpolicy.read")
    card = await world.builder.build(VIEWER, DOMAIN_A, VERSION)
    assert card is not None and card.scope_note is not None
    assert {f.field_id: f for f in card.fields}["open_policy_violations"].value is None
    assert world.violations.calls == []  # nothing was even asked of the store


async def test_violations_are_asked_for_in_the_path_domain_only() -> None:
    world = await build_world()
    world.violations.count = 3
    card = await world.builder.build(VIEWER, DOMAIN_A, VERSION)
    assert card is not None
    assert {f.field_id: f for f in card.fields}[
        "open_policy_violations"
    ].value == "3 open violations"
    customer, filters, _ = world.violations.calls[0]
    assert customer == CUSTOMER
    assert filters.domain_ids == (DOMAIN_A,) and filters.subject_id == VERSION
    assert filters.status == "open"


async def test_a_bounded_count_says_it_is_bounded() -> None:
    world = await build_world()
    world.violations.count = 200
    world.violations.more = True
    card = await world.builder.build(VIEWER, DOMAIN_A, VERSION)
    assert card is not None
    by_id = {f.field_id: f for f in card.fields}
    assert by_id["open_policy_violations"].value == "200 or more open violations"
    assert "truncated_policy" in by_id


async def test_another_domains_steward_and_other_customers_get_no_card() -> None:
    world = await build_world()
    assert await world.builder.build(OUTSIDER, DOMAIN_A, VERSION) is None
    assert await world.builder.build(OUTSIDER, DOMAIN_B, VERSION) is None
    assert await world.builder.build(VIEWER, DOMAIN_A, DEPLOYMENT) is not None


async def test_unknown_stays_unknown_never_zero() -> None:
    world = await build_world()
    card = await world.builder.build(VIEWER, DOMAIN_A, DEPLOYMENT)
    assert card is not None
    by_id = {f.field_id: f for f in card.fields}
    assert by_id["max_output_tokens"].value is None
    assert by_id["max_output_tokens"].source_kind == "not_recorded"
    for field in card.fields:
        assert field.value != "0" or field.source_kind != "not_recorded"
