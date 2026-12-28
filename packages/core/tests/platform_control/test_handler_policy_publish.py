"""``governance_policy_publish`` handler (PRP-108 criterion 3, 9 and 10)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import pytest
from neurosphere_contracts.actions.v1.target_ref import TargetRef
from neurosphere_core.actions.platform_control import (
    ACTION_KIND_MISMATCH,
    CLOUD_BOUNDARY_MISMATCH,
    EFFECT_NEUROSPHERE_STATE,
    EVIDENCE_REQUIRED,
    ROLLBACK_TOKEN_INVALID,
    ROLLBACK_UNAVAILABLE,
    TARGET_NOT_FOUND,
    TARGET_VERSION_CHANGED,
    GovernancePolicyPublishHandler,
    InMemoryPriorStateStore,
    JSONValue,
    PlatformControlRequest,
    PriorStateStore,
)
from neurosphere_core.errors import (
    CapabilityUnavailableError,
    ForbiddenError,
    InvalidSchemaError,
    NotFoundError,
    StaleVersionError,
)
from neurosphere_core.governance.policy import (
    LifecycleAuditContext,
    StoredPolicy,
    mode_change_diff,
    policy_entity_canonical_id,
    publish_diff,
    publish_target,
    publish_target_version,
)
from neurosphere_core.governance.policy.models import EnforcementBinding

from .pc_fixtures import (
    CUSTOMER,
    DOMAIN,
    OTHER_DOMAIN,
    PolicyWorld,
    ctx,
    make_scope,
    person,
    policy_draft,
    policy_world,
    request,
)

KIND = "governance_policy_publish"
SCOPE = make_scope([DOMAIN, OTHER_DOMAIN])


def _handler(
    world: PolicyWorld, cloud: str = "commercial", snapshots: PriorStateStore | None = None
) -> GovernancePolicyPublishHandler:
    return GovernancePolicyPublishHandler(
        policies=world.policies,
        bindings=world.bindings,
        lifecycle=world.lifecycle,
        catalog=world.catalog,
        snapshots=snapshots or InMemoryPriorStateStore(),
        deployment_cloud=cloud,
        clock=world.clock,
    )


def _request(stored: StoredPolicy, stage: str = "publish") -> PlatformControlRequest:
    policy = stored.policy
    return request(
        KIND,
        publish_target(policy),
        publish_target_version(policy),
        publish_diff(stage, policy),  # type: ignore[arg-type]
    )


async def _draft(world: PolicyWorld, **kw: Any) -> StoredPolicy:
    return await world.policies.create_draft(policy_draft(**kw))


async def test_plan_names_the_neurosphere_effect_and_writes_nothing() -> None:
    world = policy_world()
    stored = await _draft(world)
    handler = _handler(world)

    planned = await handler.plan(ctx(SCOPE), _request(stored))

    assert planned.would_change is True
    assert planned.evidence["effect"] == EFFECT_NEUROSPHERE_STATE
    assert planned.evidence["policy_version"] == 1
    assert planned.evidence["stage"] == "publish"
    still = await world.policies.get(CUSTOMER, "pii-guard")
    assert still is not None
    assert still.policy.status == "draft"
    assert await world.bindings.list(CUSTOMER) == []
    assert await handler.current_version(ctx(SCOPE), _request(stored)) == stored.etag


async def test_apply_publishes_through_the_lifecycle_and_stamps_the_evidence() -> None:
    world = policy_world()
    stored = await _draft(world)
    handler = _handler(world)
    run = ctx(SCOPE)

    applied = await handler.apply(run, _request(stored))

    published = await world.policies.get(CUSTOMER, "pii-guard", version=1)
    assert published is not None
    policy = published.policy
    assert policy.status == "published"
    assert policy.published_intent_id is not None
    assert policy.published_intent_id.root == run.intent_id
    assert policy.published_audit_id is not None
    assert applied.evidence["published_intent_id"] == run.intent_id
    assert applied.evidence["published_audit_id"] == policy.published_audit_id.root
    assert applied.evidence["effect"] == EFFECT_NEUROSPHERE_STATE
    assert applied.version_after == published.etag
    operations = [
        r.operation
        for r in await world.audit.read_range(f"{CUSTOMER}.governance-policy", start=0, limit=50)
    ]
    assert operations == ["govpolicy.publish", "govpolicy.publish"]
    observed = await handler.read_back(run, _request(stored))
    assert observed.matched, observed.mismatched_paths
    assert observed.observed_state["catalog_policy"] == {
        "policy_version": "1",
        "lifecycle_status": "active",
    }


async def test_a_changed_draft_is_stale() -> None:
    world = policy_world()
    stored = await _draft(world)
    confirmed = _request(stored)
    edited = policy_draft()
    edited["display_name"] = "Edited after confirm"
    await world.policies.replace_draft(edited, if_match=stored.etag)

    with pytest.raises(StaleVersionError) as info:
        await _handler(world).plan(ctx(SCOPE), confirmed)

    assert info.value.reason == TARGET_VERSION_CHANGED


async def test_an_already_published_version_is_stale_and_nothing_is_written_twice() -> None:
    world = policy_world()
    stored = await _draft(world)
    handler = _handler(world)
    await handler.apply(ctx(SCOPE), _request(stored))

    with pytest.raises(StaleVersionError) as info:
        await handler.apply(ctx(SCOPE), _request(stored))

    assert info.value.reason == TARGET_VERSION_CHANGED


async def test_a_concurrent_writer_between_plan_and_publish_is_stale_version() -> None:
    world = policy_world()
    stored = await _draft(world)
    handler = _handler(world)
    confirmed = _request(stored)
    await handler.plan(ctx(SCOPE), confirmed)
    run = ctx(SCOPE)
    await world.lifecycle.publish(
        "pii-guard",
        1,
        expected_etag=stored.etag,
        audit_ctx=LifecycleAuditContext(scope=SCOPE, correlation_id="c", intent_id=run.intent_id),
    )

    with pytest.raises(StaleVersionError):
        await handler.apply(ctx(SCOPE), confirmed)


@pytest.mark.parametrize("case", ["other_kind", "mode_diff", "version"])
async def test_a_diff_or_kind_of_another_grammar_is_action_kind_mismatch(case: str) -> None:
    world = policy_world()
    stored = await _draft(world)
    good = _request(stored)
    if case == "other_kind":
        bad = PlatformControlRequest(
            "enforcement_mode_change", good.target, good.target_version, good.proposed_diff
        )
    elif case == "mode_diff":
        diff = mode_change_diff(_binding_for(stored), "enforce")
        bad = PlatformControlRequest(KIND, good.target, good.target_version, diff)
    else:
        bad = PlatformControlRequest(KIND, good.target, "v2", good.proposed_diff)

    with pytest.raises(InvalidSchemaError) as info:
        await _handler(world).plan(ctx(SCOPE), bad)

    assert info.value.reason == ACTION_KIND_MISMATCH


def _binding_for(stored: StoredPolicy) -> EnforcementBinding:
    return EnforcementBinding.model_validate(
        {
            "schema_version": "1.2.0",
            "binding_id": "b-test",
            "cloud": "commercial",
            "customer_id": CUSTOMER,
            "domain_id": DOMAIN,
            "policy_id": stored.policy.policy_id.root,
            "point": "tool_call",
            "target": None,
            "mode": "audit",
            "state": "pending",
        }
    )


async def test_a_target_in_another_cloud_is_refused_before_any_read() -> None:
    world = policy_world()
    stored = await _draft(world)
    good = _request(stored)
    foreign = good.target.model_copy(
        update={"canonical_id": good.target.canonical_id.replace("commercial:", "government:", 1)}
    )

    with pytest.raises(ForbiddenError) as info:
        await _handler(world).plan(
            ctx(SCOPE),
            PlatformControlRequest(KIND, foreign, good.target_version, good.proposed_diff),
        )

    assert info.value.reason == CLOUD_BOUNDARY_MISMATCH


async def test_a_government_deployment_refuses_a_commercial_target() -> None:
    world = policy_world()
    stored = await _draft(world)

    with pytest.raises(ForbiddenError) as info:
        await _handler(world, cloud="government").plan(ctx(SCOPE), _request(stored))

    assert info.value.reason == CLOUD_BOUNDARY_MISMATCH


async def test_a_version_outside_the_scope_is_not_found() -> None:
    world = policy_world()
    stored = await _draft(world, domain=OTHER_DOMAIN)

    with pytest.raises(NotFoundError) as info:
        await _handler(world).plan(ctx(make_scope([DOMAIN])), _request(stored))

    assert info.value.reason == TARGET_NOT_FOUND


async def test_apply_without_the_intent_evidence_writes_nothing() -> None:
    world = policy_world()
    stored = await _draft(world)

    with pytest.raises(InvalidSchemaError) as info:
        await _handler(world).apply(ctx(SCOPE, with_ids=False), _request(stored))

    assert info.value.reason == EVIDENCE_REQUIRED
    still = await world.policies.get(CUSTOMER, "pii-guard")
    assert still is not None
    assert still.policy.status == "draft"


async def test_read_back_reads_the_store_not_the_apply_result() -> None:
    world = policy_world()
    stored = await _draft(world)
    handler = _handler(world)

    unapplied = await handler.read_back(ctx(SCOPE), _request(stored))

    assert not unapplied.matched
    assert "/status" in unapplied.mismatched_paths
    assert "/catalog_policy/shows_version" in unapplied.mismatched_paths


async def test_verify_fails_when_only_the_catalog_projection_differs() -> None:
    world = policy_world()
    stored = await _draft(world)
    handler = _handler(world)
    run = ctx(SCOPE)
    await handler.apply(run, _request(stored))
    entity_id = policy_entity_canonical_id("commercial", CUSTOMER, "pii-guard")
    entity = await world.catalog.get_entity(SCOPE, entity_id)
    assert entity is not None
    await world.catalog.deprecate_entity(SCOPE, entity_id, str(entity.model_dump()["etag"]))

    observed = await handler.read_back(run, _request(stored))

    assert not observed.matched
    assert observed.mismatched_paths == ("/catalog_policy/shows_version",)


async def test_rollback_retires_the_version_turns_new_bindings_off_and_is_idempotent() -> None:
    world = policy_world()
    stored = await _draft(world)
    handler = _handler(world)
    run = ctx(SCOPE)
    applied = await handler.apply(run, _request(stored))
    assert {b.binding.mode.root for b in await world.bindings.list(CUSTOMER) if b.binding.mode} == {
        "audit"
    }

    first = await handler.rollback(run, applied.target, applied.rollback_token)
    second = await handler.rollback(run, applied.target, applied.rollback_token)

    assert first.status == "rolled_back"
    assert second.status == "not_needed"
    rolled = await world.policies.get(CUSTOMER, "pii-guard", version=1)
    assert rolled is not None
    assert rolled.policy.status == "retired"
    entity = await world.catalog.get_entity(
        SCOPE, policy_entity_canonical_id("commercial", CUSTOMER, "pii-guard")
    )
    assert entity is not None
    assert entity.model_dump(mode="json")["lifecycle_status"] == "deprecated"
    modes = {b.binding.mode.root for b in await world.bindings.list(CUSTOMER) if b.binding.mode}
    assert modes == {"off"}


async def test_rollback_restores_the_prior_published_version_and_binding_modes() -> None:
    world = policy_world()
    handler = _handler(world)
    first = await _draft(world)
    await handler.apply(ctx(SCOPE), _request(first))
    bindings = await world.bindings.list(CUSTOMER)
    tool_call = next(b for b in bindings if b.binding.point.root == "tool_call")
    await world.bindings.set_mode(
        CUSTOMER,
        tool_call.binding.binding_id.root,
        "off",
        if_match=tool_call.etag,
        updated_by=person("c"),
    )
    before = {
        b.binding.binding_id.root: b.binding.mode.root if b.binding.mode else None
        for b in await world.bindings.list(CUSTOMER)
    }
    second = await world.policies.create_draft(policy_draft(version=2))
    assert second.policy.policy_version == 2
    run = ctx(SCOPE)
    applied = await handler.apply(run, _request(second))

    outcome = await handler.rollback(run, applied.target, applied.rollback_token)

    assert outcome.status == "rolled_back"
    entity = await world.catalog.get_entity(
        SCOPE, policy_entity_canonical_id("commercial", CUSTOMER, "pii-guard")
    )
    assert entity is not None
    projected = entity.model_dump(mode="json")
    assert (projected["policy_version"], projected["lifecycle_status"]) == ("1", "active")
    after = {
        b.binding.binding_id.root: b.binding.mode.root if b.binding.mode else None
        for b in await world.bindings.list(CUSTOMER)
    }
    assert after == before


async def _binding_modes(world: PolicyWorld) -> dict[str, str | None]:
    return {
        b.binding.binding_id.root: b.binding.mode.root if b.binding.mode else None
        for b in await world.bindings.list(CUSTOMER)
    }


async def _later_binding(world: PolicyWorld, stored: StoredPolicy) -> str:
    """A binding of the same policy created after the publish, for one specific target."""
    made = await world.bindings.ensure_bindings(
        stored.policy,
        ["tool_call"],
        "audit",
        updated_by=person("c"),
        target=TargetRef(
            canonical_id=f"commercial:{CUSTOMER}:foundry:agent:later", entity_type="agent"
        ),
    )
    return made[0].binding.binding_id.root


async def test_rollback_leaves_a_binding_created_after_the_publish_alone() -> None:
    world = policy_world()
    stored = await _draft(world)
    handler = _handler(world)
    run = ctx(SCOPE)
    applied = await handler.apply(run, _request(stored))
    created = set(await _binding_modes(world))
    later = await _later_binding(world, stored)

    await handler.rollback(run, applied.target, applied.rollback_token)

    modes = await _binding_modes(world)
    later_mode = modes.pop(later)
    assert later_mode == "audit"
    assert set(modes) == created and set(modes.values()) == {"off"}


async def test_a_snapshot_without_the_created_ids_still_rolls_back() -> None:
    """Recorded by an older release: every binding without a prior mode is turned off."""

    class OldSnapshots(InMemoryPriorStateStore):
        async def put(self, customer_id: str, key: str, payload: Mapping[str, JSONValue]) -> None:
            old = {k: v for k, v in payload.items() if k != "created_binding_ids"}
            await super().put(customer_id, key, old)

    world = policy_world()
    stored = await _draft(world)
    handler = _handler(world, snapshots=OldSnapshots())
    run = ctx(SCOPE)
    applied = await handler.apply(run, _request(stored))

    outcome = await handler.rollback(run, applied.target, applied.rollback_token)

    assert outcome.status == "rolled_back"
    assert set((await _binding_modes(world)).values()) == {"off"}


async def test_a_retire_cannot_be_rolled_back() -> None:
    world = policy_world()
    handler = _handler(world)
    stored = await _draft(world)
    await handler.apply(ctx(SCOPE), _request(stored))
    published = await world.policies.get(CUSTOMER, "pii-guard", version=1)
    assert published is not None
    run = ctx(SCOPE)
    applied = await handler.apply(run, _request(published, "retire"))
    assert applied.evidence["stage"] == "retire"
    assert (await handler.read_back(run, _request(published, "retire"))).matched

    with pytest.raises(CapabilityUnavailableError) as info:
        await handler.rollback(run, applied.target, applied.rollback_token)

    assert info.value.reason == ROLLBACK_UNAVAILABLE


async def test_a_token_for_another_target_or_kind_is_refused() -> None:
    world = policy_world()
    handler = _handler(world)
    stored = await _draft(world)
    run = ctx(SCOPE)
    applied = await handler.apply(run, _request(stored))
    other = applied.target.model_copy(
        update={"canonical_id": applied.target.canonical_id.replace("pii-guard", "other")}
    )

    with pytest.raises(InvalidSchemaError) as wrong_target:
        await handler.rollback(run, other, applied.rollback_token)
    with pytest.raises(InvalidSchemaError) as garbage:
        await handler.rollback(run, applied.target, "not-a-token")

    assert wrong_target.value.reason == ROLLBACK_TOKEN_INVALID
    assert garbage.value.reason == ROLLBACK_TOKEN_INVALID
