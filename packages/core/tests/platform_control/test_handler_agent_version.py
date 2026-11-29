"""Agent version approve and suspend: handler and diff grammar (PRP-108 criterion 6)."""

from __future__ import annotations

from typing import Any

import pytest
from neurosphere_contracts.catalog.v1.agent_version import AgentVersion
from neurosphere_core.actions.platform_control import (
    ACTION_KIND_MISMATCH,
    APPROVAL_UNCHANGED,
    BAD_AGENT_VERSION_DIFF,
    CLOUD_BOUNDARY_MISMATCH,
    EFFECT_NEUROSPHERE_STATE,
    EVIDENCE_REQUIRED,
    TARGET_NOT_FOUND,
    TARGET_VERSION_CHANGED,
    AgentVersionHandler,
    InMemoryPriorStateStore,
    PlatformControlRequest,
    PriorStateStore,
    agent_version_target,
    agent_version_target_version,
    build_approve_diff,
    build_suspend_diff,
    parse_agent_version_approve_diff,
    parse_agent_version_suspend_diff,
)
from neurosphere_core.catalog.repo import InMemoryCatalogRepository
from neurosphere_core.errors import (
    ForbiddenError,
    InvalidSchemaError,
    NotFoundError,
    StaleVersionError,
)

from .pc_fixtures import (
    DOMAIN,
    OTHER_DOMAIN,
    Clock,
    agent_version,
    ctx,
    make_scope,
    person,
    request,
    synthetic_id,
    wire_diff,
)

APPROVE = "agent_version_approve"
SUSPEND = "agent_version_suspend"
SCOPE = make_scope([DOMAIN, OTHER_DOMAIN])
APPROVER = person("c")


async def _world(**kw: Any) -> tuple[InMemoryCatalogRepository, AgentVersion]:
    repo = InMemoryCatalogRepository()
    created = await repo.create_entity(SCOPE, agent_version(**kw))
    assert isinstance(created, AgentVersion)
    return repo, created


def _handler(
    repo: InMemoryCatalogRepository,
    cloud: str = "commercial",
    snapshots: PriorStateStore | None = None,
) -> AgentVersionHandler:
    return AgentVersionHandler(
        catalog=repo,
        snapshots=snapshots or InMemoryPriorStateStore(),
        deployment_cloud=cloud,
        clock=Clock(),
    )


def _approve(entity: AgentVersion, **kw: Any) -> PlatformControlRequest:
    return request(
        APPROVE,
        agent_version_target(entity),
        agent_version_target_version(entity),
        build_approve_diff(entity.lifecycle_status.root, **kw),
    )


def _suspend(entity: AgentVersion, reason: str = "policy_violation") -> PlatformControlRequest:
    return request(
        SUSPEND,
        agent_version_target(entity),
        agent_version_target_version(entity),
        build_suspend_diff(entity.lifecycle_status.root, reason),
    )


async def _get(repo: InMemoryCatalogRepository, entity: AgentVersion) -> AgentVersion:
    found = await repo.get_entity(SCOPE, entity.id)
    assert isinstance(found, AgentVersion)
    return found


# --- grammar --------------------------------------------------------------------------------


def test_the_grammar_round_trips() -> None:
    draft = parse_agent_version_approve_diff(
        build_approve_diff("draft", policy_id="agent-registration", policy_version=2)
    )
    active = parse_agent_version_approve_diff(build_approve_diff("active"))
    suspend = parse_agent_version_suspend_diff(build_suspend_diff("active", "policy_violation"))

    assert (draft.activate, draft.policy_id, draft.policy_version) == (
        True,
        "agent-registration",
        2,
    )
    assert (active.activate, active.policy_id, active.policy_version) == (False, None, None)
    assert (suspend.lifecycle_status, suspend.reason_code) == ("active", "policy_violation")


@pytest.mark.parametrize(
    "operations",
    [
        # a draft that is not activated
        [
            {"op": "test", "path": "/lifecycle_status", "value": "draft"},
            {"op": "replace", "path": "/approval/state", "value": "approved"},
            {"op": "replace", "path": "/approval/policy_id", "value": None},
            {"op": "replace", "path": "/approval/policy_version", "value": None},
        ],
        # an active version "activated" again
        [
            {"op": "test", "path": "/lifecycle_status", "value": "active"},
            {"op": "replace", "path": "/approval/state", "value": "approved"},
            {"op": "replace", "path": "/lifecycle_status", "value": "active"},
            {"op": "replace", "path": "/approval/policy_id", "value": None},
            {"op": "replace", "path": "/approval/policy_version", "value": None},
        ],
        # a deprecated version approved
        [
            {"op": "test", "path": "/lifecycle_status", "value": "deprecated"},
            {"op": "replace", "path": "/approval/state", "value": "approved"},
            {"op": "replace", "path": "/approval/policy_id", "value": None},
            {"op": "replace", "path": "/approval/policy_version", "value": None},
        ],
        # policy id without version
        [
            {"op": "test", "path": "/lifecycle_status", "value": "active"},
            {"op": "replace", "path": "/approval/state", "value": "approved"},
            {"op": "replace", "path": "/approval/policy_id", "value": "agent-registration"},
            {"op": "replace", "path": "/approval/policy_version", "value": None},
        ],
        # the suspend grammar
        [
            {"op": "test", "path": "/lifecycle_status", "value": "active"},
            {"op": "replace", "path": "/approval/state", "value": "suspended"},
            {"op": "replace", "path": "/approval/reason_code", "value": "policy_violation"},
        ],
    ],
)
def test_every_other_approve_grammar_is_refused(operations: list[dict[str, Any]]) -> None:
    with pytest.raises(InvalidSchemaError) as info:
        parse_agent_version_approve_diff(wire_diff(operations))

    assert info.value.reason == BAD_AGENT_VERSION_DIFF


@pytest.mark.parametrize(
    "operations",
    [
        [
            {"op": "test", "path": "/lifecycle_status", "value": "active"},
            {"op": "replace", "path": "/approval/state", "value": "suspended"},
            {"op": "replace", "path": "/approval/reason_code", "value": "Free text"},
        ],
        [
            {"op": "test", "path": "/lifecycle_status", "value": "active"},
            {"op": "replace", "path": "/approval/state", "value": "suspended"},
            {"op": "replace", "path": "/approval/reason_code", "value": "policy_violation"},
            {"op": "replace", "path": "/lifecycle_status", "value": "retired"},
        ],
        [
            {"op": "test", "path": "/lifecycle_status", "value": "active"},
            {"op": "replace", "path": "/approval/state", "value": "approved"},
            {"op": "replace", "path": "/approval/reason_code", "value": "policy_violation"},
        ],
    ],
)
def test_every_other_suspend_grammar_is_refused(operations: list[dict[str, Any]]) -> None:
    with pytest.raises(InvalidSchemaError) as info:
        parse_agent_version_suspend_diff(wire_diff(operations))

    assert info.value.reason == BAD_AGENT_VERSION_DIFF


# --- approve --------------------------------------------------------------------------------


async def test_approving_a_draft_activates_it_and_stamps_the_approval_block() -> None:
    repo, entity = await _world(
        lifecycle="draft", approval={"state": "pending", "requested_at": "2026-11-20T09:00:00Z"}
    )
    handler = _handler(repo)
    run = ctx(SCOPE, decided_by=APPROVER)
    req = _approve(entity, policy_id="agent-registration", policy_version=3)

    planned = await handler.plan(run, req)
    assert (await _get(repo, entity)).etag == entity.etag
    applied = await handler.apply(run, req)

    stored = await _get(repo, entity)
    assert stored.lifecycle_status.root == "active"
    approval = stored.model_dump(mode="json")["approval"]
    assert approval["state"] == "approved"
    assert approval["intent_id"] == run.intent_id
    assert approval["audit_id"] == run.audit_id
    assert approval["decided_by"] == APPROVER
    assert approval["decided_at"] is not None
    assert approval["requested_at"] == "2026-11-20T09:00:00Z"
    assert (approval["policy_id"], approval["policy_version"]) == ("agent-registration", 3)
    assert planned.evidence["effect"] == EFFECT_NEUROSPHERE_STATE
    assert planned.evidence["lifecycle_after"] == "active"
    assert applied.evidence["intent_id"] == run.intent_id
    assert applied.version_after == stored.etag.root
    observed = await handler.read_back(run, req)
    assert observed.matched, observed.mismatched_paths


async def test_approving_an_active_version_leaves_the_lifecycle_alone() -> None:
    repo, entity = await _world(lifecycle="active")
    run = ctx(SCOPE)

    await _handler(repo).apply(run, _approve(entity))

    stored = await _get(repo, entity)
    assert stored.lifecycle_status.root == "active"
    assert stored.approval is not None
    assert stored.approval.state.root == "approved"


async def test_suspending_keeps_the_lifecycle_and_records_the_reason() -> None:
    repo, entity = await _world(
        lifecycle="active",
        approval={"state": "approved", "policy_id": "agent-registration", "policy_version": 2},
    )
    handler = _handler(repo)
    run = ctx(SCOPE, decided_by=APPROVER)

    await handler.apply(run, _suspend(entity))

    stored = await _get(repo, entity)
    approval = stored.model_dump(mode="json")["approval"]
    assert stored.lifecycle_status.root == "active"
    assert approval["state"] == "suspended"
    assert approval["reason_code"] == "policy_violation"
    assert approval["intent_id"] == run.intent_id
    assert (approval["policy_id"], approval["policy_version"]) == ("agent-registration", 2)
    assert (await handler.read_back(run, _suspend(entity))).matched


async def test_an_entity_changed_since_confirm_is_stale() -> None:
    repo, entity = await _world(lifecycle="draft")
    confirmed = _approve(entity)
    edited = AgentVersion.model_validate(
        {**entity.model_dump(mode="json"), "version_label": "v3-edited"}
    )
    await repo.update_entity(SCOPE, edited, entity.etag.root)

    with pytest.raises(StaleVersionError) as info:
        await _handler(repo).plan(ctx(SCOPE), confirmed)

    assert info.value.reason == TARGET_VERSION_CHANGED


async def test_a_lifecycle_precondition_that_no_longer_holds_is_stale() -> None:
    repo, entity = await _world(lifecycle="active")
    good = _approve(entity)
    wrong = PlatformControlRequest(
        APPROVE, good.target, good.target_version, build_approve_diff("draft")
    )

    with pytest.raises(StaleVersionError):
        await _handler(repo).plan(ctx(SCOPE), wrong)


async def test_a_suspend_diff_under_approve_is_action_kind_mismatch() -> None:
    repo, entity = await _world(lifecycle="active")
    good = _suspend(entity)

    with pytest.raises(InvalidSchemaError) as info:
        await _handler(repo).plan(
            ctx(SCOPE),
            PlatformControlRequest(APPROVE, good.target, good.target_version, good.proposed_diff),
        )
    with pytest.raises(InvalidSchemaError) as other_type:
        await _handler(repo).plan(
            ctx(SCOPE),
            PlatformControlRequest(
                SUSPEND,
                good.target.model_copy(update={"entity_type": "agent"}),
                good.target_version,
                good.proposed_diff,
            ),
        )

    assert info.value.reason == ACTION_KIND_MISMATCH
    assert other_type.value.reason == ACTION_KIND_MISMATCH


async def test_a_target_in_another_cloud_is_refused() -> None:
    repo, entity = await _world(lifecycle="draft")
    good = _approve(entity)
    foreign = good.target.model_copy(
        update={"canonical_id": good.target.canonical_id.replace("commercial:", "government:", 1)}
    )

    with pytest.raises(ForbiddenError) as info:
        await _handler(repo).plan(
            ctx(SCOPE),
            PlatformControlRequest(APPROVE, foreign, good.target_version, good.proposed_diff),
        )
    with pytest.raises(ForbiddenError) as deployment:
        await _handler(repo, "government").plan(ctx(SCOPE), good)

    assert info.value.reason == CLOUD_BOUNDARY_MISMATCH
    assert deployment.value.reason == CLOUD_BOUNDARY_MISMATCH


async def test_an_entity_outside_the_scope_is_not_found() -> None:
    repo, entity = await _world(lifecycle="draft", domain=OTHER_DOMAIN)

    with pytest.raises(NotFoundError) as info:
        await _handler(repo).plan(ctx(make_scope([DOMAIN])), _approve(entity))

    assert info.value.reason == TARGET_NOT_FOUND


async def test_suspending_a_suspended_version_changes_nothing() -> None:
    repo, entity = await _world(lifecycle="active", approval={"state": "suspended"})

    with pytest.raises(InvalidSchemaError) as info:
        await _handler(repo).plan(ctx(SCOPE), _suspend(entity))

    assert info.value.reason == APPROVAL_UNCHANGED


async def test_apply_needs_the_intent_evidence() -> None:
    repo, entity = await _world(lifecycle="draft")

    with pytest.raises(InvalidSchemaError) as info:
        await _handler(repo).apply(ctx(SCOPE, with_ids=False), _approve(entity))

    assert info.value.reason == EVIDENCE_REQUIRED
    assert (await _get(repo, entity)).etag == entity.etag


async def test_read_back_reports_a_mismatch_when_the_store_differs() -> None:
    repo, entity = await _world(lifecycle="draft")
    handler = _handler(repo)
    run = ctx(SCOPE)
    await handler.apply(run, _approve(entity))
    stored = await _get(repo, entity)
    reverted = AgentVersion.model_validate(
        {**stored.model_dump(mode="json"), "approval": {"state": "pending"}}
    )
    await repo.update_entity(SCOPE, reverted, stored.etag.root)

    observed = await handler.read_back(run, _approve(entity))

    assert not observed.matched
    assert "/approval/state" in observed.mismatched_paths
    assert "/approval/intent_id" in observed.mismatched_paths


async def test_read_back_checks_the_executed_intent_id() -> None:
    repo, entity = await _world(lifecycle="draft")
    handler = _handler(repo)
    await handler.apply(ctx(SCOPE), _approve(entity))

    other = await handler.read_back(ctx(SCOPE, intent_id=synthetic_id()), _approve(entity))

    assert other.mismatched_paths[0] == "/approval/intent_id"


async def test_rollback_restores_the_prior_block_and_lifecycle_and_is_idempotent() -> None:
    prior = {"state": "pending", "requested_at": "2026-11-20T09:00:00Z"}
    repo, entity = await _world(lifecycle="draft", approval=prior)
    handler = _handler(repo)
    run = ctx(SCOPE)
    applied = await handler.apply(run, _approve(entity))

    first = await handler.rollback(run, applied.target, applied.rollback_token)
    second = await handler.rollback(run, applied.target, applied.rollback_token)

    assert (first.status, second.status) == ("rolled_back", "not_needed")
    stored = await _get(repo, entity)
    assert stored.lifecycle_status.root == "draft"
    dumped = stored.model_dump(mode="json")["approval"]
    assert dumped["state"] == "pending"
    assert dumped["requested_at"] == "2026-11-20T09:00:00Z"
    assert dumped["intent_id"] is None
    assert first.version_after == stored.etag.root


async def test_rollback_restores_a_missing_approval_block() -> None:
    repo, entity = await _world(lifecycle="active")
    handler = _handler(repo)
    run = ctx(SCOPE)
    applied = await handler.apply(run, _suspend(entity))

    outcome = await handler.rollback(run, applied.target, applied.rollback_token)

    assert outcome.status == "rolled_back"
    assert (await _get(repo, entity)).approval is None
