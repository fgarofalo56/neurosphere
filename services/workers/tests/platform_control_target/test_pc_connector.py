"""``PlatformControlConnector``: manifest, dry run evidence, audited apply/rollback, refusals.

PRP-108 item 3. The connector writes NeuroSphere's own state under the worker's derived scope;
apply and rollback need the executed intent's ids bound by the executor (never the diff).
"""

from __future__ import annotations

import contextvars
import dataclasses
import json
from collections.abc import Awaitable, Callable
from typing import Any

import pytest
from neurosphere_connector.manifest import manifest_issues
from neurosphere_connector.write import ApplyResult, WriteRequest, WriteTargetRegistry
from neurosphere_contracts.actions.v1.target_ref import TargetRef
from neurosphere_core.actions.platform_control import (
    ACTION_KIND_MISMATCH,
    CLOUD_BOUNDARY_MISMATCH,
    EFFECT_NEUROSPHERE_STATE,
    EVIDENCE_REQUIRED,
    ROLLBACK_UNAVAILABLE,
    TARGET_VERSION_CHANGED,
    build_approve_diff,
)
from neurosphere_core.actions.targets import (
    PLATFORM_CONTROL_ACTION_KINDS,
    PLATFORM_CONTROL_CONNECTOR,
)
from neurosphere_core.audit import domain_audit_chain_id
from neurosphere_core.errors import (
    CapabilityUnavailableError,
    DependencyTransientError,
    ForbiddenError,
    InvalidSchemaError,
    NeuroSphereError,
    StaleVersionError,
)
from neurosphere_workers.actions.platform_control import _EXECUTION as EXECUTION
from neurosphere_workers.actions.platform_control import (
    APPLY_OPERATION,
    EFFECT_LABEL,
    ROLLBACK_OPERATION,
    TARGET_DOMAIN_MISMATCH,
    WORKER_SCOPE_DENIED,
    WORKER_SCOPE_UNAVAILABLE,
    ExecutionIds,
    PlatformControlConnector,
    PlatformControlDryRunResult,
    bound_execution,
)

from .pc_target_support import (
    APPROVER_ID,
    CLOUD,
    CUSTOMER,
    DOMAIN,
    KINDS,
    OTHER_DOMAIN,
    Change,
    World,
    make_scope,
    make_world,
    synthetic_id,
)

CHAIN = domain_audit_chain_id(CUSTOMER, DOMAIN)
#: Capture policy body values that must never reach an audit record.
CONTENT_MARKERS = ("otel-gateway", "Support bot capture", "detectors-1.0", "No unapproved")


def write_request(change: Change) -> WriteRequest:
    return WriteRequest(
        target=change.target, target_version=change.target_version, proposed_diff=change.diff
    )


def ids_for(change: Change, *, domain: str = DOMAIN) -> ExecutionIds:
    intent_id = synthetic_id()
    return ExecutionIds(
        intent_id=intent_id,
        audit_id=synthetic_id(),
        decided_by=APPROVER_ID,
        correlation_id=f"platform-control-{intent_id[:8]}",
        customer_id=CUSTOMER,
        domain_id=domain,
        action_kind=change.kind,
        target_id=change.target.canonical_id,
    )


async def bound[T](ids: ExecutionIds | None, call: Callable[[], Awaitable[T]]) -> T:
    """Run ``call`` with ``ids`` bound, as the executor does for one pass."""
    token = EXECUTION.set(ids)
    try:
        return await call()
    finally:
        EXECUTION.reset(token)


async def audit_records(world: World) -> list[dict[str, Any]]:
    records = await world.audit.read_range(CHAIN, start=0, limit=100)
    return [r.model_dump(mode="json") for r in records]


# -- manifest and registration -----------------------------------------------------------------


async def test_manifest_is_a_valid_write_target_for_both_clouds() -> None:
    world = await make_world()
    manifest = world.connector.manifest
    assert manifest.name == PLATFORM_CONTROL_CONNECTOR
    assert manifest.advisory is False
    assert world.connector.advisory is False
    assert manifest.write_support.supported is True
    assert set(manifest.write_support.actions) == set(PLATFORM_CONTROL_ACTION_KINDS)
    assert "action_execution" in manifest.capabilities
    assert set(manifest.supported_clouds) == {"commercial", "government"}
    assert manifest_issues(manifest.model_dump(mode="json")) == []
    registry = WriteTargetRegistry()
    registry.register(world.connector)
    for kind in KINDS:
        assert registry.supports(PLATFORM_CONTROL_CONNECTOR, kind)


def test_the_connector_refuses_a_bad_cloud_or_audit() -> None:
    with pytest.raises(ValueError):
        PlatformControlConnector(
            object(),  # type: ignore[arg-type]
            audit=object(),  # type: ignore[arg-type]
            scopes=object(),  # type: ignore[arg-type]
            deployment_cloud="aws",
        )


# -- dry run -------------------------------------------------------------------------------------


@pytest.mark.parametrize("kind", KINDS)
async def test_dry_run_names_the_neurosphere_effect_and_writes_nothing(kind: str) -> None:
    world = await make_world()
    change = world.change(kind)
    before = await audit_records(world)

    planned = await world.connector.dry_run(write_request(change))

    assert isinstance(planned, PlatformControlDryRunResult)
    assert planned.target_version == change.target_version
    assert planned.evidence["effect"] == EFFECT_NEUROSPHERE_STATE
    assert planned.evidence["effect_label"] == EFFECT_LABEL == "NeuroSphere state change"
    assert planned.evidence["action_kind"] == kind
    assert await audit_records(world) == before
    assert len(world.snapshots) == 0
    # Bound ids for this target do not change the dry run.
    again = await bound(ids_for(change), lambda: world.connector.dry_run(write_request(change)))
    assert again.evidence == planned.evidence


async def test_dry_run_maps_handler_refusals_unchanged() -> None:
    world = await make_world()
    approve = world.change("agent_version_approve")
    stale = WriteRequest(
        target=approve.target, target_version="other-etag", proposed_diff=approve.diff
    )
    with pytest.raises(StaleVersionError) as caught:
        await world.connector.dry_run(stale)
    assert caught.value.reason == TARGET_VERSION_CHANGED

    gov = TargetRef(
        canonical_id=approve.target.canonical_id.replace(CLOUD, "government", 1),
        entity_type="agent_version",
    )
    with pytest.raises(ForbiddenError) as boundary:
        await world.connector.dry_run(
            WriteRequest(target=gov, target_version="etag", proposed_diff=approve.diff)
        )
    assert boundary.value.reason == CLOUD_BOUNDARY_MISMATCH

    capture = world.change("capture_policy_change")
    wrong = WriteRequest(
        target=approve.target, target_version=approve.target_version, proposed_diff=capture.diff
    )
    with pytest.raises(NeuroSphereError) as mismatch:
        await world.connector.dry_run(wrong)
    assert mismatch.value.reason == ACTION_KIND_MISMATCH

    unknown = WriteRequest(
        target=TargetRef(canonical_id=approve.target.canonical_id, entity_type="grant"),
        target_version="v",
        proposed_diff=approve.diff,
    )
    with pytest.raises(NeuroSphereError) as nobody:
        await world.connector.dry_run(unknown)
    assert nobody.value.reason == ACTION_KIND_MISMATCH


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("with_ids", [False, True])
async def test_dry_run_refuses_what_the_worker_could_not_apply(kind: str, with_ids: bool) -> None:
    """Issue #732: without ``catalog.curate`` in the target's domain the plan itself is refused,
    on the API's validation path (no ids) and on the worker's."""
    world = await make_world(make_scope(role="viewer"))
    change = world.change(kind)
    ids = ids_for(change) if with_ids else None
    with pytest.raises(ForbiddenError) as denied:
        await bound(ids, lambda: world.connector.dry_run(write_request(change)))
    assert denied.value.reason == WORKER_SCOPE_DENIED


async def test_dry_run_refuses_an_intent_of_another_domain() -> None:
    world = await make_world(make_scope((DOMAIN, OTHER_DOMAIN)))
    change = world.change("capture_policy_change")
    ids = ids_for(change, domain=OTHER_DOMAIN)
    with pytest.raises(ForbiddenError) as caught:
        await bound(ids, lambda: world.connector.dry_run(write_request(change)))
    assert caught.value.reason == TARGET_DOMAIN_MISMATCH


async def test_an_unavailable_worker_scope_is_transient() -> None:
    world = await make_world()
    world.scopes.error = RuntimeError("no tenant")
    with pytest.raises(DependencyTransientError) as caught:
        await world.connector.dry_run(write_request(world.change("enforcement_mode_change")))
    assert caught.value.reason == WORKER_SCOPE_UNAVAILABLE


# -- apply, verify, rollback ---------------------------------------------------------------------


@pytest.mark.parametrize("kind", KINDS)
async def test_apply_is_audited_before_and_after_with_ids_only(kind: str) -> None:
    world = await make_world()
    change = world.change(kind)
    ids = ids_for(change)
    request = write_request(change)

    applied = await bound(ids, lambda: world.connector.apply(request))
    verified = await bound(ids, lambda: world.connector.verify(request))

    assert applied.version_before == change.target_version
    assert applied.rollback_token is not None
    assert verified.matched, verified.mismatched_paths
    records = [r for r in await audit_records(world) if r["operation"] == APPLY_OPERATION]
    assert [r["kind"] for r in records] == ["before", "after"]
    for record in records:
        assert record["intent_id"] == ids.intent_id
        assert record["channel"] == "worker"
        assert record["subject"]["target"] == change.target.model_dump(mode="json")
        assert record["subject"]["snapshot_ref"] is None
    assert records[0]["subject"]["target_version"] == change.target_version
    assert records[1]["subject"]["target_version"] == applied.version_after
    assert records[1]["outcome"]["detail"] == f"effect={EFFECT_NEUROSPHERE_STATE}.kind={kind}"
    text = json.dumps(records)
    for marker in CONTENT_MARKERS:
        assert marker not in text
    assert ids.audit_id not in text  # the approval id is digested, never stored in clear
    assert world.scope.to_contract().principal.principal_pseudonym in text


async def test_rollback_is_audited_and_restores_the_prior_state() -> None:
    world = await make_world()
    change = world.change("enforcement_mode_change")
    ids = ids_for(change)
    request = write_request(change)
    applied = await bound(ids, lambda: world.connector.apply(request))

    undone = await bound(ids, lambda: world.connector.rollback(applied))

    assert undone.status == "rolled_back"
    fresh = await world.bindings.get(CUSTOMER, world.binding.binding.binding_id.root)
    assert fresh is not None and fresh.binding.mode is not None
    assert fresh.binding.mode.root == "audit"
    records = [r for r in await audit_records(world) if r["operation"] == ROLLBACK_OPERATION]
    assert [r["kind"] for r in records] == ["before", "after"]
    assert records[1]["outcome"]["result"] == "rolled_back"
    assert records[1]["outcome"]["detail"] == (
        f"effect={EFFECT_NEUROSPHERE_STATE}.kind=enforcement_mode_change.rollback=rolled_back"
    )
    assert all(r["intent_id"] == ids.intent_id for r in records)


async def test_a_refused_apply_is_audited_failed_with_its_reason() -> None:
    world = await make_world()
    change = world.change("agent_version_approve")
    ids = ids_for(change)
    moved = WriteRequest(
        target=change.target, target_version=change.target_version, proposed_diff=change.diff
    )
    # The entity changes after the connector planned: the handler's own re-plan refuses.
    original = world.connector._handlers.require(  # pyright: ignore[reportPrivateUsage]
        change.kind, "agent_version"
    )
    real_apply = original.apply

    async def stale_apply(*args: Any) -> Any:
        raise StaleVersionError("moved", reason=TARGET_VERSION_CHANGED)

    original.apply = stale_apply  # type: ignore[method-assign]
    try:
        with pytest.raises(StaleVersionError):
            await bound(ids, lambda: world.connector.apply(moved))
    finally:
        original.apply = real_apply  # type: ignore[method-assign]
    records = [r for r in await audit_records(world) if r["operation"] == APPLY_OPERATION]
    assert [r["kind"] for r in records] == ["before", "after"]
    assert records[1]["outcome"]["result"] == "failed"
    assert records[1]["outcome"]["detail"] == (
        f"effect={EFFECT_NEUROSPHERE_STATE}.refused={TARGET_VERSION_CHANGED}"
    )


# -- missing or mismatched context -------------------------------------------------------------


async def test_apply_and_rollback_without_bound_ids_are_refused_and_write_nothing() -> None:
    world = await make_world()
    change = world.change("agent_version_approve")
    request = write_request(change)
    assert bound_execution() is None

    with pytest.raises(InvalidSchemaError) as missing:
        await world.connector.apply(request)
    assert missing.value.reason == EVIDENCE_REQUIRED

    # Ids bound for ANOTHER target are not this request's ids.
    other = ids_for(world.change("enforcement_mode_change"))
    with pytest.raises(InvalidSchemaError) as foreign:
        await bound(other, lambda: world.connector.apply(request))
    assert foreign.value.reason == EVIDENCE_REQUIRED

    applied = ApplyResult(
        target=change.target,
        version_before=change.target_version,
        version_after="etag-after",
        applied_diff=change.diff,
        rollback_token="pc1:{}",  # noqa: S106 - a token format, not a credential
    )
    with pytest.raises(InvalidSchemaError) as no_ids:
        await world.connector.rollback(applied)
    assert no_ids.value.reason == EVIDENCE_REQUIRED
    assert await audit_records(world) == []
    entity = await world.catalog.get_entity(world.scope, change.target.canonical_id)
    assert entity is not None and dict(entity.model_dump(mode="json"))["approval"] is None


async def test_ids_in_the_diff_are_never_used() -> None:
    world = await make_world()
    change = world.change("agent_version_approve")
    smuggled = build_approve_diff("draft")
    ops = [
        op.model_dump(mode="json", by_alias=True, exclude_unset=True) for op in smuggled.operations
    ]
    ops.append({"op": "replace", "path": "/approval/intent_id", "value": synthetic_id()})
    tampered = WriteRequest.model_validate(
        {
            "target": change.target.model_dump(mode="json"),
            "target_version": change.target_version,
            "proposed_diff": {"format": "json_patch", "operations": ops},
        }
    )
    with pytest.raises(NeuroSphereError) as caught:
        await world.connector.dry_run(tampered)
    assert caught.value.reason == ACTION_KIND_MISMATCH
    with pytest.raises(InvalidSchemaError) as refused:
        await world.connector.apply(tampered)
    assert refused.value.reason == EVIDENCE_REQUIRED


async def test_a_rollback_without_a_token_is_unavailable() -> None:
    world = await make_world()
    change = world.change("enforcement_mode_change")
    discovered = ApplyResult(
        target=change.target,
        version_before=change.target_version,
        version_after=None,
        applied_diff=change.diff,
        rollback_token=None,
    )
    with pytest.raises(CapabilityUnavailableError) as caught:
        await bound(ids_for(change), lambda: world.connector.rollback(discovered))
    assert caught.value.reason == ROLLBACK_UNAVAILABLE


async def test_the_worker_needs_curate_in_the_intent_domain() -> None:
    viewer = make_scope(role="viewer")
    world = await make_world(viewer)
    change = world.change("enforcement_mode_change")
    with pytest.raises(ForbiddenError) as denied:
        await bound(ids_for(change), lambda: world.connector.apply(write_request(change)))
    assert denied.value.reason == WORKER_SCOPE_DENIED
    assert await audit_records(world) == []


async def test_a_target_outside_the_intent_domain_is_refused() -> None:
    world = await make_world(make_scope((DOMAIN, OTHER_DOMAIN)))
    change = world.change("enforcement_mode_change")
    ids = ids_for(change, domain=OTHER_DOMAIN)
    with pytest.raises(ForbiddenError) as caught:
        await bound(ids, lambda: world.connector.apply(write_request(change)))
    assert caught.value.reason == TARGET_DOMAIN_MISMATCH


@pytest.mark.parametrize("kind", KINDS)
async def test_a_rollback_stays_in_the_intent_domain(kind: str) -> None:
    """The worker may curate both domains; a rollback bound to one never writes in the other."""
    world = await make_world(make_scope((DOMAIN, OTHER_DOMAIN)))
    change = world.change(kind)
    ids = ids_for(change)
    request = write_request(change)
    applied = await bound(ids, lambda: world.connector.apply(request))
    foreign = dataclasses.replace(ids, domain_id=OTHER_DOMAIN)

    with pytest.raises(ForbiddenError) as caught:
        await bound(foreign, lambda: world.connector.rollback(applied))

    assert caught.value.reason == TARGET_DOMAIN_MISMATCH
    assert (await bound(ids, lambda: world.connector.verify(request))).matched


async def test_the_context_variable_is_isolated_per_task() -> None:
    world = await make_world()
    change = world.change("agent_version_approve")
    seen: list[ExecutionIds | None] = []

    def probe() -> None:
        seen.append(bound_execution())

    await bound(ids_for(change), lambda: _noop())
    contextvars.copy_context().run(probe)
    assert seen == [None]


async def _noop() -> None:
    return None
