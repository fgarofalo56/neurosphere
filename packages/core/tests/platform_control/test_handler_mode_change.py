"""``enforcement_mode_change`` handler (PRP-108 criteria 4 and 10)."""

from __future__ import annotations

import pytest
from neurosphere_core.actions.platform_control import (
    ACTION_KIND_MISMATCH,
    CLOUD_BOUNDARY_MISMATCH,
    EFFECT_NEUROSPHERE_STATE,
    EVIDENCE_REQUIRED,
    POINT_CANNOT_ENFORCE,
    TARGET_NOT_FOUND,
    TARGET_VERSION_CHANGED,
    EnforcementModeChangeHandler,
    PlatformControlRequest,
    point_can_enforce,
)
from neurosphere_core.errors import (
    CapabilityUnavailableError,
    ForbiddenError,
    InvalidSchemaError,
    NotFoundError,
    StaleVersionError,
)
from neurosphere_core.governance.policy import (
    ENFORCEMENT_POINT_CAPABILITIES,
    InMemoryBindingStore,
    StoredBinding,
    mode_change_diff,
    mode_change_target,
    mode_change_target_version,
    publish_diff,
)
from neurosphere_core.governance.policy.models import EnforcementModeName

from .pc_fixtures import (
    CUSTOMER,
    DOMAIN,
    Clock,
    ctx,
    dom,
    make_scope,
    person,
    policy_draft,
    policy_model,
    request,
    wire_diff,
)

KIND = "enforcement_mode_change"
SCOPE = make_scope([DOMAIN])
GOV_DOMAIN = dom("support", "government")
GOV_SCOPE = make_scope([GOV_DOMAIN], cloud="government")


async def _world(
    cloud: str = "commercial",
) -> tuple[InMemoryBindingStore, dict[str, StoredBinding]]:
    store = InMemoryBindingStore(cloud=cloud)  # type: ignore[arg-type]
    domain = DOMAIN if cloud == "commercial" else GOV_DOMAIN
    policy = policy_model(policy_draft(cloud=cloud, domain=domain, all_kinds=True))
    made = await store.ensure_bindings(
        policy, ["gateway", "sdk", "tool_call"], "audit", updated_by=person("b", cloud)
    )
    return store, {b.binding.point.root: b for b in made}


def _handler(
    store: InMemoryBindingStore, cloud: str = "commercial"
) -> EnforcementModeChangeHandler:
    return EnforcementModeChangeHandler(bindings=store, deployment_cloud=cloud, clock=Clock())


def _request(
    stored: StoredBinding, mode: EnforcementModeName = "enforce"
) -> PlatformControlRequest:
    return request(
        KIND,
        mode_change_target(stored.binding),
        mode_change_target_version(stored.version),
        mode_change_diff(stored.binding, mode),
    )


async def _reload(store: InMemoryBindingStore, stored: StoredBinding) -> StoredBinding:
    fresh = await store.get(CUSTOMER, stored.binding.binding_id.root)
    assert fresh is not None
    return fresh


def test_point_capability_follows_the_shipped_table_and_the_gateway_cloud_limit() -> None:
    for point, capability in ENFORCEMENT_POINT_CAPABILITIES.items():
        expected = capability.can_block
        assert point_can_enforce(point, "commercial") is expected
    assert point_can_enforce("gateway", "government") is False
    assert point_can_enforce("tool_call", "government") is True
    assert point_can_enforce("evaluator", "commercial") is False


async def test_enforce_on_a_blocking_point_plans_applies_stamps_and_verifies() -> None:
    store, bindings = await _world()
    handler = _handler(store)
    run = ctx(SCOPE)
    tool_call = bindings["tool_call"]

    planned = await handler.plan(run, _request(tool_call))
    applied = await handler.apply(run, _request(tool_call))

    assert planned.evidence["effect"] == EFFECT_NEUROSPHERE_STATE
    assert planned.evidence["mode_after"] == "enforce"
    fresh = await _reload(store, tool_call)
    binding = fresh.binding
    assert binding.mode is not None
    assert binding.mode.root == "enforce"
    assert binding.last_intent_id is not None
    assert binding.last_intent_id.root == run.intent_id
    assert binding.last_audit_id is not None
    assert binding.last_audit_id.root == run.audit_id
    assert binding.last_verified_at is not None
    assert applied.evidence["last_verified_at"] == binding.last_verified_at.root
    assert applied.version_after == f"v{fresh.version}"
    observed = await handler.read_back(run, _request(tool_call))
    assert observed.matched, observed.mismatched_paths


async def test_gateway_enforce_in_government_is_refused_and_nothing_is_written() -> None:
    store, bindings = await _world("government")
    gateway = bindings["gateway"]
    handler = _handler(store, "government")

    with pytest.raises(CapabilityUnavailableError) as planned:
        await handler.plan(ctx(GOV_SCOPE), _request(gateway))
    with pytest.raises(CapabilityUnavailableError) as applied:
        await handler.apply(ctx(GOV_SCOPE), _request(gateway))

    assert planned.value.reason == POINT_CANNOT_ENFORCE
    assert applied.value.reason == POINT_CANNOT_ENFORCE
    fresh = await _reload(store, gateway)
    assert fresh.version == gateway.version
    assert fresh.binding.mode is not None
    assert fresh.binding.mode.root == "audit"


async def test_gateway_enforce_in_commercial_is_allowed() -> None:
    store, bindings = await _world()

    planned = await _handler(store).plan(ctx(SCOPE), _request(bindings["gateway"]))

    assert planned.evidence["point"] == "gateway"


async def test_a_point_that_never_blocks_cannot_enforce_but_can_go_off() -> None:
    store, bindings = await _world()
    handler = _handler(store)

    with pytest.raises(CapabilityUnavailableError) as info:
        await handler.plan(ctx(SCOPE), _request(bindings["sdk"]))
    off = await handler.plan(ctx(SCOPE), _request(bindings["sdk"], "off"))

    assert info.value.reason == POINT_CANNOT_ENFORCE
    assert off.evidence["mode_after"] == "off"


async def test_a_binding_changed_since_confirm_is_stale() -> None:
    store, bindings = await _world()
    tool_call = bindings["tool_call"]
    confirmed = _request(tool_call)
    await store.set_mode(
        CUSTOMER,
        tool_call.binding.binding_id.root,
        "off",
        if_match=tool_call.etag,
        updated_by=person("c"),
    )

    with pytest.raises(StaleVersionError) as info:
        await _handler(store).plan(ctx(SCOPE), confirmed)

    assert info.value.reason == TARGET_VERSION_CHANGED


async def test_a_mode_precondition_that_no_longer_holds_is_stale() -> None:
    store, bindings = await _world()
    tool_call = bindings["tool_call"]
    good = _request(tool_call)
    from_off = wire_diff(
        [
            {"op": "test", "path": "/mode", "value": "off"},
            {"op": "replace", "path": "/mode", "value": "enforce"},
        ]
    )

    with pytest.raises(StaleVersionError) as info:
        await _handler(store).plan(
            ctx(SCOPE), PlatformControlRequest(KIND, good.target, good.target_version, from_off)
        )

    assert info.value.reason == TARGET_VERSION_CHANGED


async def test_a_publish_diff_is_action_kind_mismatch() -> None:
    store, bindings = await _world()
    good = _request(bindings["tool_call"])
    diff = publish_diff("publish", policy_model(policy_draft()))

    with pytest.raises(InvalidSchemaError) as info:
        await _handler(store).plan(
            ctx(SCOPE), PlatformControlRequest(KIND, good.target, good.target_version, diff)
        )

    assert info.value.reason == ACTION_KIND_MISMATCH


async def test_a_binding_in_another_cloud_is_refused() -> None:
    store, bindings = await _world("government")

    with pytest.raises(ForbiddenError) as info:
        await _handler(store, "commercial").plan(ctx(SCOPE), _request(bindings["tool_call"]))

    assert info.value.reason == CLOUD_BOUNDARY_MISMATCH


async def test_a_binding_outside_the_scope_is_not_found() -> None:
    store, bindings = await _world()

    with pytest.raises(NotFoundError) as info:
        await _handler(store).plan(ctx(make_scope([dom("finance")])), _request(bindings["gateway"]))

    assert info.value.reason == TARGET_NOT_FOUND


async def test_apply_needs_the_intent_evidence() -> None:
    store, bindings = await _world()
    tool_call = bindings["tool_call"]

    with pytest.raises(InvalidSchemaError) as info:
        await _handler(store).apply(ctx(SCOPE, with_ids=False), _request(tool_call))

    assert info.value.reason == EVIDENCE_REQUIRED
    assert (await _reload(store, tool_call)).version == tool_call.version


async def test_read_back_reports_a_mismatch_when_the_store_differs() -> None:
    store, bindings = await _world()
    handler = _handler(store)
    run = ctx(SCOPE)
    tool_call = bindings["tool_call"]
    await handler.apply(run, _request(tool_call))
    moved = await _reload(store, tool_call)
    await store.set_mode(
        CUSTOMER,
        moved.binding.binding_id.root,
        "audit",
        if_match=moved.etag,
        updated_by=person("c"),
    )

    observed = await handler.read_back(run, _request(tool_call))

    assert not observed.matched
    assert "/mode" in observed.mismatched_paths
    assert observed.observed_state["mode"] == "audit"


async def test_rollback_restores_the_prior_mode_and_is_idempotent() -> None:
    store, bindings = await _world()
    handler = _handler(store)
    run = ctx(SCOPE)
    tool_call = bindings["tool_call"]
    applied = await handler.apply(run, _request(tool_call))

    first = await handler.rollback(run, applied.target, applied.rollback_token)
    second = await handler.rollback(run, applied.target, applied.rollback_token)

    assert first.status == "rolled_back"
    assert second.status == "not_needed"
    fresh = await _reload(store, tool_call)
    assert fresh.binding.mode is not None
    assert fresh.binding.mode.root == "audit"


async def test_rollback_leaves_a_later_change_alone() -> None:
    store, bindings = await _world()
    handler = _handler(store)
    run = ctx(SCOPE)
    tool_call = bindings["tool_call"]
    applied = await handler.apply(run, _request(tool_call))
    moved = await _reload(store, tool_call)
    await store.set_mode(
        CUSTOMER, moved.binding.binding_id.root, "off", if_match=moved.etag, updated_by=person("c")
    )

    outcome = await handler.rollback(run, applied.target, applied.rollback_token)

    assert outcome.status == "not_needed"
    fresh = await _reload(store, tool_call)
    assert fresh.binding.mode is not None
    assert fresh.binding.mode.root == "off"
