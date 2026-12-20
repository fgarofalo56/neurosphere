"""PRP-127 criterion 2: determinations are append-only, caller-attributed and complete."""

from __future__ import annotations

import dataclasses

import pytest
from neurosphere_core.errors import ForbiddenError, InvalidSchemaError, StaleVersionError
from neurosphere_core.risk.service import (
    ANSWERS_INCOMPLETE,
    UNKNOWN_QUESTION,
    UNKNOWN_QUESTIONNAIRE,
)
from neurosphere_core.risk.store import DeterminationStore

from .risk_world import (
    ALL_ANSWERS,
    DOMAIN_A,
    SERVICE,
    STEWARD,
    STEWARD_2,
    VIEWER,
    build_world,
    determination,
    drafted,
    principal_id,
)


async def test_a_determination_is_attributed_to_the_caller_and_becomes_current() -> None:
    world = build_world()
    system = await drafted(world)
    made, updated = await world.service.record_determination(
        STEWARD_2,
        DOMAIN_A,
        "claims-triage",
        determination("high"),
        if_match=system.etag,
        correlation_id="c",
    )
    record = made.determination
    assert record.determined_by.root == principal_id("c")  # never from the body
    assert record.tier == "high"  # stored as given; nothing computed
    assert record.framework == "internal"
    assert record.questionnaire_id.root == "ai-use-v1"
    assert updated.system.current_determination_id == record.determination_id.root


async def test_a_new_determination_supersedes_and_the_old_one_is_unchanged() -> None:
    world = build_world()
    system = await drafted(world)
    first, after_first = await world.service.record_determination(
        STEWARD,
        DOMAIN_A,
        "claims-triage",
        determination("minimal"),
        if_match=system.etag,
        correlation_id="c",
    )
    second, after_second = await world.service.record_determination(
        STEWARD,
        DOMAIN_A,
        "claims-triage",
        determination("limited"),
        if_match=after_first.etag,
        correlation_id="c",
    )
    assert (
        after_second.system.current_determination_id == second.determination.determination_id.root
    )
    old = await world.stores.determinations.get(
        "acme", DOMAIN_A, first.determination.determination_id.root
    )
    assert old is not None and old.determination == first.determination
    history = await world.service.list_determinations(
        VIEWER, DOMAIN_A, "claims-triage", correlation_id="c"
    )
    assert {h.determination.tier for h in history} == {"minimal", "limited"}


def test_the_determination_store_has_no_edit_path() -> None:
    assert not hasattr(DeterminationStore, "replace")
    assert not hasattr(DeterminationStore, "delete")


async def test_a_stale_system_etag_records_nothing() -> None:
    world = build_world()
    system = await drafted(world)
    await world.service.record_determination(
        STEWARD,
        DOMAIN_A,
        "claims-triage",
        determination(),
        if_match=system.etag,
        correlation_id="c",
    )
    with pytest.raises(StaleVersionError):
        await world.service.record_determination(
            STEWARD,
            DOMAIN_A,
            "claims-triage",
            determination(),
            if_match=system.etag,
            correlation_id="c",
        )


async def test_every_required_question_needs_an_answer_and_unknown_is_allowed() -> None:
    world = build_world()
    system = await drafted(world)
    with pytest.raises(InvalidSchemaError) as caught:
        await world.service.record_determination(
            STEWARD,
            DOMAIN_A,
            "claims-triage",
            determination(answers=ALL_ANSWERS[:-1]),
            if_match=system.etag,
            correlation_id="c",
        )
    assert caught.value.reason == ANSWERS_INCOMPLETE
    extra = (*ALL_ANSWERS, {"question_id": "made-up", "answer": "yes"})
    with pytest.raises(InvalidSchemaError) as caught:
        await world.service.record_determination(
            STEWARD,
            DOMAIN_A,
            "claims-triage",
            determination(answers=extra),
            if_match=system.etag,
            correlation_id="c",
        )
    assert caught.value.reason == UNKNOWN_QUESTION
    wrong = dataclasses.replace(determination(), questionnaire_version="9")
    with pytest.raises(InvalidSchemaError) as caught:
        await world.service.record_determination(
            STEWARD, DOMAIN_A, "claims-triage", wrong, if_match=system.etag, correlation_id="c"
        )
    assert caught.value.reason == UNKNOWN_QUESTIONNAIRE


async def test_a_tier_outside_the_contract_tokens_is_refused() -> None:
    world = build_world()
    system = await drafted(world)
    with pytest.raises(InvalidSchemaError):
        await world.service.record_determination(
            STEWARD,
            DOMAIN_A,
            "claims-triage",
            determination("catastrophic"),
            if_match=system.etag,
            correlation_id="c",
        )


async def test_only_a_person_with_risk_manage_records() -> None:
    world = build_world()
    system = await drafted(world)
    with pytest.raises(ForbiddenError):
        await world.service.record_determination(
            VIEWER,
            DOMAIN_A,
            "claims-triage",
            determination(),
            if_match=system.etag,
            correlation_id="c",
        )
    with pytest.raises(InvalidSchemaError) as caught:
        await world.service.record_determination(
            SERVICE,
            DOMAIN_A,
            "claims-triage",
            determination(),
            if_match=system.etag,
            correlation_id="c",
        )
    assert caught.value.reason == "person_required"


async def test_answer_notes_never_reach_the_audit_chain() -> None:
    world = build_world()
    system = await drafted(world)
    answers = [dict(a, note="Customer note naming a person") for a in ALL_ANSWERS]
    await world.service.record_determination(
        STEWARD,
        DOMAIN_A,
        "claims-triage",
        determination(answers=answers),
        if_match=system.etag,
        correlation_id="c",
    )
    assert "Customer note naming a person" not in world.audit_text()
