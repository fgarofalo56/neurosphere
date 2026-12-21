"""PRP-131 items 1-2: authorization before state, scope, idempotency, audit, from-evaluation."""

from __future__ import annotations

from typing import Any

import pytest
from neurosphere_core.errors import (
    ForbiddenError,
    InvalidSchemaError,
    NotFoundError,
    StaleVersionError,
)
from neurosphere_core.evaluation.safety import (
    CONFLICT,
    EVALUATION_NOT_FOUND,
    NO_SAFETY_DIMENSION,
    SAFETY_PERMISSION_MISSING,
    SUBJECT_KIND_UNSUPPORTED,
    SUBJECT_NOT_FOUND,
    RecordOutcome,
)
from neurosphere_core.scope import IdentityScope

from .safety_world import (
    AGENT_A,
    ANALYST,
    AUDITOR,
    DEPLOY_A,
    DOMAIN_A,
    DOMAIN_B,
    EXPIRED,
    OUTSIDER,
    STEWARD,
    STEWARD_2,
    TOOL_A,
    VERSION_A,
    VERSION_B,
    VIEWER,
    World,
    build_world,
    evaluation_result,
    fresh_key,
    principal_id,
    request,
)


async def _record(world: World, scope: IdentityScope = STEWARD, **patch: Any) -> RecordOutcome:
    return await world.service.record(
        scope, DOMAIN_A, VERSION_A, request(**patch), correlation_id="c1"
    )


async def test_a_steward_records_with_server_set_identity_and_an_audit_pair() -> None:
    world = build_world()
    outcome = await _record(world)
    record = outcome.record
    assert outcome.created
    assert record.recorded_by.root == principal_id("b")
    assert record.recorded_at.root == "2026-12-01T12:00:00Z"
    assert record.origin == "imported"
    kinds = [r["kind"] for r in world.audit_records()]
    assert kinds.count("before") == 1 and kinds.count("after") == 1


@pytest.mark.parametrize("who", [VIEWER, ANALYST, AUDITOR, OUTSIDER, EXPIRED])
async def test_every_other_caller_is_refused_before_any_lookup(who: IdentityScope) -> None:
    world = build_world()
    with pytest.raises(ForbiddenError) as raised:
        await world.service.record(who, DOMAIN_A, VERSION_A, request(), correlation_id="c1")
    assert raised.value.reason == SAFETY_PERMISSION_MISSING
    assert world.lookups == []  # nothing was read, so nothing can be learned
    assert [r["kind"] for r in world.audit_records()] == ["denied"] or not world.audit_records()


async def test_an_unknown_foreign_or_out_of_scope_subject_is_one_404() -> None:
    world = build_world()
    ghost = "commercial:acme:foundry:agent_version:ghost/v1"
    for subject in (ghost, VERSION_B):  # VERSION_B is in domain B: visible to STEWARD, wrong path
        with pytest.raises(NotFoundError) as raised:
            await world.service.record(STEWARD_2, DOMAIN_A, subject, request(), correlation_id="c1")
        assert raised.value.reason == SUBJECT_NOT_FOUND
    with pytest.raises(NotFoundError):  # a record in domain B named under domain A
        await world.service.record(STEWARD, DOMAIN_A, VERSION_B, request(), correlation_id="c1")
    assert world.store._docs == {}


async def test_only_versions_and_deployments_are_recordable() -> None:
    world = build_world()
    for subject in (AGENT_A, TOOL_A):
        with pytest.raises(InvalidSchemaError) as raised:
            await world.service.record(STEWARD, DOMAIN_A, subject, request(), correlation_id="c1")
        assert raised.value.reason == SUBJECT_KIND_UNSUPPORTED
    done = await world.service.record(STEWARD, DOMAIN_A, DEPLOY_A, request(), correlation_id="c2")
    assert done.created


async def test_a_replay_with_the_same_key_is_a_no_op_returning_the_original() -> None:
    world = build_world()
    key = fresh_key()
    first = await world.service.record(
        STEWARD, DOMAIN_A, VERSION_A, request(idempotency_key=key), correlation_id="c1"
    )
    audit_count = len(world.audit_records())
    again = await world.service.record(
        STEWARD, DOMAIN_A, VERSION_A, request(idempotency_key=key), correlation_id="c2"
    )
    assert first.created and not again.created
    assert again.record.record_id.root == first.record.record_id.root
    assert len(world.audit_records()) == audit_count  # a replay writes nothing
    assert len(world.store._docs) == 1


async def test_the_same_key_with_another_body_is_a_conflict_not_an_overwrite() -> None:
    world = build_world()
    key = fresh_key()
    await world.service.record(
        STEWARD, DOMAIN_A, VERSION_A, request(idempotency_key=key), correlation_id="c1"
    )
    with pytest.raises(StaleVersionError) as raised:
        await world.service.record(
            STEWARD,
            DOMAIN_A,
            VERSION_A,
            request(idempotency_key=key, passed=True),
            correlation_id="c2",
        )
    assert raised.value.reason == CONFLICT
    only = next(iter(world.store._docs.values()))
    assert only["passed"] is None


async def test_two_stewards_with_the_same_key_do_not_collide() -> None:
    world = build_world()
    key = fresh_key()
    one = await world.service.record(
        STEWARD, DOMAIN_A, VERSION_A, request(idempotency_key=key), correlation_id="c1"
    )
    two = await world.service.record(
        STEWARD_2,
        DOMAIN_A,
        VERSION_A,
        request(idempotency_key=key, passed=False),
        correlation_id="c2",
    )
    assert one.created and two.created
    assert one.record.record_id.root != two.record.record_id.root
    assert len(world.store._docs) == 2


async def test_unknown_stays_null() -> None:
    world = build_world()
    outcome = await world.service.record(
        STEWARD, DOMAIN_A, VERSION_A, request(findings=None, passed=None), correlation_id="c1"
    )
    counts = outcome.record.findings_by_severity.model_dump(mode="json")
    assert set(counts.values()) == {None}
    assert outcome.record.passed is None


async def test_from_evaluation_copies_pointers_and_is_idempotent_per_principal() -> None:
    world = build_world()
    result = evaluation_result()
    world.evaluations.results[result.evaluation_id.root] = result
    eid = result.evaluation_id.root
    first = await world.service.record_from_evaluation(
        STEWARD, DOMAIN_A, VERSION_A, eid, correlation_id="c1"
    )
    again = await world.service.record_from_evaluation(
        STEWARD, DOMAIN_A, VERSION_A, eid, correlation_id="c2"
    )
    other = await world.service.record_from_evaluation(
        STEWARD_2, DOMAIN_A, VERSION_A, eid, correlation_id="c3"
    )
    assert first.created and not again.created and other.created
    assert first.record.record_id.root != other.record.record_id.root
    assert first.record.origin == "internal"


async def test_from_evaluation_refuses_a_foreign_wrong_subject_or_missing_evaluation() -> None:
    world = build_world()
    result = evaluation_result()
    world.evaluations.results[result.evaluation_id.root] = result
    eid = result.evaluation_id.root
    # The evaluation belongs to VERSION_A; the path names the deployment: same 404 as a ghost id.
    for evaluation in (eid, "eval:ghost"):
        subject = DEPLOY_A if evaluation == eid else VERSION_A
        with pytest.raises(NotFoundError) as raised:
            await world.service.record_from_evaluation(
                STEWARD, DOMAIN_A, subject, evaluation, correlation_id="c1"
            )
        assert raised.value.reason == EVALUATION_NOT_FOUND
    # A steward of the other domain never reaches the evaluation (denied first, nothing read).
    with pytest.raises(ForbiddenError):
        await world.service.record_from_evaluation(
            OUTSIDER, DOMAIN_A, VERSION_A, eid, correlation_id="c1"
        )
    foreign = evaluation_result(domain_id=DOMAIN_B)
    world.evaluations.results["eval:foreign"] = foreign
    with pytest.raises(NotFoundError):
        await world.service.record_from_evaluation(
            STEWARD, DOMAIN_A, VERSION_A, "eval:foreign", correlation_id="c1"
        )
    assert world.store._docs == {}


async def test_from_evaluation_needs_the_safety_dimension() -> None:
    world = build_world()
    result = evaluation_result()
    raw = result.model_dump(mode="json")
    raw["evaluation_id"] = "eval:no-safety"
    raw["scores"] = [s for s in raw["scores"] if s["dimension"] != "safety"]
    world.evaluations.results["eval:no-safety"] = type(result).model_validate(raw)
    with pytest.raises(InvalidSchemaError) as raised:
        await world.service.record_from_evaluation(
            STEWARD, DOMAIN_A, VERSION_A, "eval:no-safety", correlation_id="c1"
        )
    assert raised.value.reason == NO_SAFETY_DIMENSION


async def test_audit_carries_ids_and_hashes_only() -> None:
    world = build_world()
    canary = "canary-evidence-token-1f2e3d"
    await world.service.record(
        STEWARD,
        DOMAIN_A,
        VERSION_A,
        request(
            attack_categories=("canary-category-9a8b",),
            tool_ref="canary-tool-7c6d",
            evidence_refs=(canary,),
        ),
        correlation_id="c1",
    )
    text = world.audit_text()
    for needle in (canary, "canary-category-9a8b", "canary-tool-7c6d", "reports.example"):
        assert needle not in text
