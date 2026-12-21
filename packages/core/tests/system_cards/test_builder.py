"""PRP-131 item 3: the card, its provenance per field, the hash and the no-verdict wording."""

from __future__ import annotations

from typing import Any

from neurosphere_contracts.risk.v1.system_card import SystemCard
from neurosphere_core.cards import AGENT_FIELDS, MODEL_FIELDS, CardBuilder, CardSources

from .cards_world import (
    AGENT,
    DEPLOYMENT,
    DOMAIN_A,
    DOMAIN_B,
    OTHER_VERSION,
    STEWARD,
    TOOL,
    VERSION,
    VIEWER,
    add_risk,
    add_safety,
    build_world,
    evaluation_result,
    principal_id,
)


def rows(card: SystemCard) -> dict[str, Any]:
    return {f.field_id: f for f in card.fields}


async def test_a_version_card_has_every_field_with_a_source_or_not_recorded() -> None:
    world = await build_world()
    card = await world.builder.build(VIEWER, DOMAIN_A, VERSION)
    assert card is not None and card.card_kind == "agent_card"
    by_id = rows(card)
    expected = [s.field_id for s in AGENT_FIELDS if s.field_id != "current_version"]
    assert [f.field_id for f in card.fields] == expected
    for field in card.fields:
        if field.source_kind == "not_recorded":
            assert field.value is None and field.source_ref is None
        else:
            assert field.value is not None and field.source_ref is not None
    assert by_id["version_label"].value == "v3"
    assert by_id["version_label"].source_kind == "catalog"
    assert by_id["version_label"].source_ref.root == VERSION
    assert "state approved" in by_id["approval"].value
    assert DEPLOYMENT in by_id["models"].value
    assert TOOL in by_id["tools"].value
    assert "grounding_source:index/hr-policies" in by_id["data_sources"].value
    assert "foundry:owner:team-payments" in by_id["owner"].value
    for missing in ("risk_tier", "safety_evaluation", "eval_groundedness", "intended_use"):
        assert by_id[missing].source_kind == "not_recorded"
    assert by_id["open_policy_violations"].value == "0 open violations"


async def test_a_model_deployment_card() -> None:
    world = await build_world()
    card = await world.builder.build(VIEWER, DOMAIN_A, DEPLOYMENT)
    assert card is not None and card.card_kind == "model_card"
    assert [f.field_id for f in card.fields] == [s.field_id for s in MODEL_FIELDS]
    by_id = rows(card)
    assert by_id["model_name"].value == "gpt-4o"
    assert by_id["supports_tool_calling"].value == "true"
    assert VERSION in by_id["used_by"].value
    # Unknown stays unknown: the example has max_output_tokens null.
    assert by_id["max_output_tokens"].source_kind == "not_recorded"
    assert by_id["max_output_tokens"].value is None


async def test_an_agent_resolves_to_its_current_version_and_says_so() -> None:
    world = await build_world()
    card = await world.builder.build(VIEWER, DOMAIN_A, AGENT)
    assert card is not None and card.subject_id == AGENT
    by_id = rows(card)
    assert VERSION in by_id["current_version"].value
    assert "current version" in by_id["current_version"].value
    assert by_id["version_label"].value == "v3"


async def test_an_agent_with_no_resolvable_version_is_not_recorded_not_an_error() -> None:
    world = await build_world()
    agent = await world.catalog.get_entity(STEWARD, AGENT)
    assert agent is not None
    changed = agent.model_copy(update={"current_version_id": None})
    await world.catalog.update_entity(STEWARD, changed, agent.etag.root)
    card = await world.builder.build(VIEWER, DOMAIN_A, AGENT)
    assert card is not None
    by_id = rows(card)
    assert by_id["current_version"].source_kind == "not_recorded"
    assert by_id["version_label"].source_kind == "not_recorded"
    assert by_id["agent"].source_kind == "catalog"


async def test_the_same_facts_give_identical_fields_and_hash_and_a_change_moves_it() -> None:
    world = await build_world()
    first = await world.builder.build(VIEWER, DOMAIN_A, VERSION)
    second = await world.builder.build(VIEWER, DOMAIN_A, VERSION)
    assert first is not None and second is not None
    assert first.fields == second.fields
    assert first.export_sha256 == second.export_sha256
    await add_safety(world)
    third = await world.builder.build(VIEWER, DOMAIN_A, VERSION)
    assert third is not None and third.export_sha256 != first.export_sha256
    await add_safety(world, performed_at="2026-11-25T10:00:00Z")
    fourth = await world.builder.build(VIEWER, DOMAIN_A, VERSION)
    assert fourth is not None and fourth.export_sha256 != third.export_sha256


async def test_with_every_source_absent_the_card_still_builds() -> None:
    world = await build_world()
    bare = CardBuilder(CardSources(catalog=world.catalog))
    card = await bare.build(VIEWER, DOMAIN_A, VERSION)
    assert card is not None
    by_id = rows(card)
    for field_id in ("risk_tier", "safety_evaluation", "eval_safety", "open_policy_violations"):
        assert by_id[field_id].source_kind == "not_recorded"
    assert card.scope_note is None


async def test_the_risk_tier_reads_exactly_the_recorded_determination() -> None:
    world = await build_world()
    await add_risk(world, tier="high", intended_use="Triage claims.")
    card = await world.builder.build(VIEWER, DOMAIN_A, VERSION)
    assert card is not None
    tier = rows(card)["risk_tier"]
    assert tier.source_kind == "risk" and tier.source_ref.root == "det-1"
    assert tier.value == (
        f"recorded by {principal_id('b')} on 2026-11-02T00:00:00Z "
        "against questionnaire ai-use-v1 1: high"
    )
    use = rows(card)["intended_use"]
    assert use.value.endswith(": Triage claims.") and use.source_kind == "risk"


async def test_an_evaluation_shows_judge_calibration_and_uncertainty_never_a_bare_number() -> None:
    world = await build_world()
    await world.evaluations.put_result(evaluation_result())
    card = await world.builder.build(VIEWER, DOMAIN_A, VERSION)
    assert card is not None
    grounded = rows(card)["eval_groundedness"]
    assert grounded.source_ref.root == "evaluation:eval:offline-42"
    text = grounded.value
    for needle in (
        "0.82",
        "scale of 0 to 1",
        "400 items",
        "uncertainty bootstrap",
        "0.78 to 0.86",
        "judge llm_judge",
        "calibration uncalibrated",
        "dataset ds:support-golden version 2026.09.1",
    ):
        assert needle in text, needle
    # The safety dimension was not scored: unknown stays unknown, shown as "not scored".
    assert rows(card)["eval_safety"].value.startswith("not scored")


async def test_a_safety_record_shows_unknown_counts_as_not_reported() -> None:
    world = await build_world()
    record = await add_safety(world)
    card = await world.builder.build(VIEWER, DOMAIN_A, VERSION)
    assert card is not None
    safety = rows(card)["safety_evaluation"]
    assert safety.source_kind == "safety_evaluation"
    assert safety.source_ref.root == record.record_id.root
    assert (
        "critical 0, high 2, medium not reported, low not reported, info not reported"
        in safety.value
    )
    assert "pass flag not reported" in safety.value
    assert "dataset not reported" in safety.value


async def test_subjects_that_have_no_card_are_none() -> None:
    world = await build_world()
    assert await world.builder.build(VIEWER, DOMAIN_A, TOOL) is None
    assert await world.builder.build(VIEWER, DOMAIN_B, VERSION) is None  # wrong domain
    assert await world.builder.build(VIEWER, DOMAIN_A, OTHER_VERSION) is None  # missing
    assert (
        await world.builder.build(VIEWER, DOMAIN_A, "commercial:acme:x:agent_version:a/b") is None
    )
