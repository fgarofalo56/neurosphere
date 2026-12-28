"""The real executor runs each platform-control kind end to end (PRP-108 item 3).

An approved intent of each of the five kinds executes through ``PlatformControlExecutor``: the
executor binds the stored intent's ids and its approval, the connector writes NeuroSphere state
under the worker's scope, and ``verify`` reads the store back. A verify mismatch rolls back and
the prior state is restored. ``NS_PLATFORM_CONTROL_ENABLED=false`` leaves the kinds advisory.
Composed with APIM publication recording, both behaviours hold.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from neurosphere_connector.write import (
    ApplyResult,
    DryRunResult,
    OperationCheck,
    RollbackResult,
    VerifyResult,
    WriteRequest,
    WriteTargetRegistry,
)
from neurosphere_contracts.catalog.v1.agent_version import AgentVersion
from neurosphere_core.actions import StoredIntent
from neurosphere_core.actions.platform_control import EVIDENCE_REQUIRED
from neurosphere_core.actions.targets import PLATFORM_CONTROL_CONNECTOR
from neurosphere_core.audit import domain_audit_chain_id
from neurosphere_core.clients import ClientLifetime
from neurosphere_core.cloud import CloudName, Settings
from neurosphere_core.errors import CapabilityUnavailableError, DependencyTransientError
from neurosphere_workers.actions import DEFAULT_ACTION_CONNECTORS, resolve_connector
from neurosphere_workers.actions import apim as apim_module
from neurosphere_workers.actions.executor import ActionExecutor
from neurosphere_workers.actions.platform_control import (
    APPLY_OPERATION,
    APPROVAL_UNRESOLVED,
    PlatformControlConnector,
    PlatformControlExecutor,
    PlatformControlPublicationExecutor,
    PlatformControlSettings,
    bound_execution,
    compose_platform_control_executor,
    load_platform_control_settings,
    register_platform_control_target,
)
from neurosphere_workers.runtime.factories import register_write_targets
from neurosphere_workers.runtime.settings import ApimWriteSettings, FoundryWriteSettings

from .pc_target_support import (
    APPROVER_ID,
    CAPTURE_ID,
    CUSTOMER,
    DOMAIN,
    KINDS,
    PUBLISH_POLICY,
    Harness,
    World,
    make_world,
)


def registry_with(connector: object) -> WriteTargetRegistry:
    registry = WriteTargetRegistry()
    registry.register(connector)
    return registry


def executor(h: Harness, registry: WriteTargetRegistry) -> PlatformControlExecutor:
    return PlatformControlExecutor(
        h.service,
        registry,
        approvals=h.approvals,
        execution_control=h.control,
        worker_id="exec-pc-1",
    )


async def approval_audit_id(h: Harness, stored: StoredIntent) -> str:
    assert stored.review_item_id is not None
    item = await h.approvals.get(stored.review_item_id)
    assert item is not None and item.decision_id is not None
    audit_id = h.approvals.audit_ids[item.decision_id]
    assert audit_id != item.decision_id
    return audit_id


async def agent(world: World) -> AgentVersion:
    found = await world.catalog.get_entity(world.scope, world.agent.id)
    assert isinstance(found, AgentVersion)
    return found


async def assert_applied(world: World, kind: str, intent_id: str, approval_id: str) -> None:
    if kind in ("agent_version_approve", "agent_version_suspend"):
        entity = await agent(world)
        approval = entity.approval
        assert approval is not None
        assert approval.intent_id is not None and approval.intent_id.root == intent_id
        assert approval.audit_id is not None and approval.audit_id.root == approval_id
        assert approval.decided_by is not None and approval.decided_by.root == APPROVER_ID
        if kind == "agent_version_approve":
            assert approval.state.root == "approved"
            assert entity.lifecycle_status.root == "active"
        else:
            assert approval.state.root == "suspended"
            assert entity.lifecycle_status.root == "draft"
    elif kind == "capture_policy_change":
        stored = await world.capture.get(CAPTURE_ID, customer_id=CUSTOMER)
        assert stored is not None
        policy = stored.policy
        assert policy.state == "active"
        assert policy.approved_intent_id is not None
        assert policy.approved_intent_id.root == intent_id
        assert policy.approved_audit_id is not None
        assert policy.approved_audit_id.root == approval_id
    elif kind == "governance_policy_publish":
        stored = await world.policies.get(CUSTOMER, PUBLISH_POLICY, version=1)
        assert stored is not None
        assert stored.policy.status == "published"
        published = stored.policy.published_intent_id
        assert published is not None and published.root == intent_id
    else:
        binding = await world.bindings.get(CUSTOMER, world.binding.binding.binding_id.root)
        assert binding is not None and binding.binding.mode is not None
        assert binding.binding.mode.root == "enforce"
        assert binding.binding.last_intent_id is not None
        assert binding.binding.last_intent_id.root == intent_id
        assert binding.binding.last_audit_id is not None
        assert binding.binding.last_audit_id.root == approval_id


@pytest.mark.parametrize("kind", KINDS)
async def test_an_approved_intent_of_each_kind_succeeds_with_verify_matched(kind: str) -> None:
    world, h = await make_world(), Harness()
    key = await h.approved(world.change(kind))

    report = await executor(h, registry_with(world.connector)).execute(key)

    assert (report.outcome, report.reason, report.state) == ("succeeded", None, "succeeded")
    stored = await h.current(key)
    assert stored.execution is not None and stored.execution.verify_matched is True
    await assert_applied(world, kind, key.intent_id, await approval_audit_id(h, stored))
    records = await world.audit.read_range(
        domain_audit_chain_id(CUSTOMER, DOMAIN), start=0, limit=100
    )
    assert [r.kind for r in records if r.operation == APPLY_OPERATION] == ["before", "after"]
    assert bound_execution() is None  # reset after the pass


class MismatchingVerify:
    """The real connector whose ``verify`` reports a mismatch (a read-back that disagrees)."""

    def __init__(self, inner: PlatformControlConnector) -> None:
        self.inner = inner

    @property
    def manifest(self) -> Any:
        return self.inner.manifest

    @property
    def advisory(self) -> bool:
        return False

    async def dry_run(self, request: WriteRequest) -> DryRunResult:
        return await self.inner.dry_run(request)

    async def apply(self, request: WriteRequest) -> ApplyResult:
        return await self.inner.apply(request)

    async def verify(self, request: WriteRequest) -> VerifyResult:
        real = await self.inner.verify(request)
        forced = OperationCheck(op="test", path="/forced", matched=False, observed=None)
        return real.model_copy(update={"checks": (*real.checks, forced)})

    async def rollback(self, applied: ApplyResult) -> RollbackResult:
        return await self.inner.rollback(applied)


@pytest.mark.parametrize(
    "kind", ["agent_version_approve", "enforcement_mode_change", "capture_policy_change"]
)
async def test_a_verify_mismatch_rolls_back_and_restores_the_prior_state(kind: str) -> None:
    world, h = await make_world(), Harness()
    key = await h.approved(world.change(kind))

    report = await executor(h, registry_with(MismatchingVerify(world.connector))).execute(key)

    assert (report.outcome, report.reason) == ("rolled_back", "verification_failed")
    stored = await h.current(key)
    assert stored.execution is not None and stored.execution.rolled_back is True
    if kind == "agent_version_approve":
        entity = await agent(world)
        assert entity.approval is None
        assert entity.lifecycle_status.root == "draft"
    elif kind == "enforcement_mode_change":
        binding = await world.bindings.get(CUSTOMER, world.binding.binding.binding_id.root)
        assert binding is not None and binding.binding.mode is not None
        assert binding.binding.mode.root == "audit"
    else:
        policy = await world.capture.get(CAPTURE_ID, customer_id=CUSTOMER)
        assert policy is not None and policy.policy.state == "proposed"


async def test_without_an_approval_record_apply_is_refused_and_nothing_changes() -> None:
    world, h = await make_world(), Harness()
    key = await h.approved(world.change("agent_version_approve"), record=False)

    report = await executor(h, registry_with(world.connector)).execute(key)

    assert report.outcome == "failed"
    assert report.reason == EVIDENCE_REQUIRED
    assert (await agent(world)).approval is None


async def test_an_approval_without_its_audit_record_is_refused() -> None:
    world, h = await make_world(), Harness()
    key = await h.approved(world.change("agent_version_approve"))
    h.approvals.audit_ids.clear()

    report = await executor(h, registry_with(world.connector)).execute(key)

    assert (report.outcome, report.reason) == ("failed", EVIDENCE_REQUIRED)
    assert (await agent(world)).approval is None


async def test_two_intents_running_together_keep_their_own_ids() -> None:
    """One executor, two passes interleaved at every store read: each change carries its own
    intent and approval, never the other's."""
    world, h = await make_world(), Harness()
    capture = await h.approved(world.change("capture_policy_change"))
    approve = await h.approved(world.change("agent_version_approve"))
    real = world.scopes.get

    async def yielding() -> Any:
        for _ in range(5):
            await asyncio.sleep(0)
        return await real()

    world.scopes.get = yielding  # type: ignore[method-assign]
    shared = executor(h, registry_with(world.connector))
    reports = await asyncio.gather(shared.execute(capture), shared.execute(approve))

    assert [r.outcome for r in reports] == ["succeeded", "succeeded"]
    for key, kind in ((capture, "capture_policy_change"), (approve, "agent_version_approve")):
        audit_id = await approval_audit_id(h, await h.current(key))
        await assert_applied(world, kind, key.intent_id, audit_id)
    assert bound_execution() is None


async def test_a_rejected_or_foreign_decision_binds_no_ids() -> None:
    world, h = await make_world(), Harness()
    key = await h.approved(world.change("enforcement_mode_change"), record=False)
    h.approvals.record(await h.current(key), decision="rejected")

    report = await executor(h, registry_with(world.connector)).execute(key)

    assert (report.outcome, report.reason) == ("failed", EVIDENCE_REQUIRED)


async def test_an_approval_store_outage_defers_the_pass() -> None:
    world, h = await make_world(), Harness()
    key = await h.approved(world.change("enforcement_mode_change"))
    h.approvals.error = DependencyTransientError("down", reason="hitl_store_unavailable")

    report = await executor(h, registry_with(world.connector)).execute(key)

    assert (report.outcome, report.reason) == ("deferred", APPROVAL_UNRESOLVED)
    assert (await h.current(key)).state == "executing"
    h.approvals.error = None
    retried = await executor(h, registry_with(world.connector)).execute(key)
    assert retried.outcome == "succeeded"


async def test_other_kinds_never_read_the_approval() -> None:
    world, h = await make_world(), Harness()
    key = await h.approved(world.change("enforcement_mode_change"))
    stored = await h.current(key)
    other = stored.model_copy(
        update={"intent": stored.intent.model_copy(update={"action_kind": "model_deployment_swap"})}
    )
    await h.store.replace(other, if_match=stored.etag or "")

    report = await executor(h, registry_with(world.connector)).execute(key)

    assert report.outcome == "failed"  # no connector for that kind here
    assert h.approvals.reads == 0


# -- the switch ------------------------------------------------------------------------------------


def test_the_setting_defaults_on_and_reads_its_own_prefix(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NS_PLATFORM_CONTROL_ENABLED", raising=False)
    assert load_platform_control_settings().enabled is True
    monkeypatch.setenv("NS_PLATFORM_CONTROL_ENABLED", "false")
    assert load_platform_control_settings().enabled is False
    monkeypatch.setenv("NS_PLATFORM_CONTROL_ENABLED", "maybe")
    with pytest.raises(ValueError):
        load_platform_control_settings()


async def test_disabled_leaves_every_kind_advisory(monkeypatch: pytest.MonkeyPatch) -> None:
    world, h = await make_world(), Harness()
    monkeypatch.setenv("NS_PLATFORM_CONTROL_ENABLED", "false")
    registry = WriteTargetRegistry()

    assert register_platform_control_target(registry, world.stores()) is False

    assert registry.names() == ()
    for kind in KINDS:
        with pytest.raises(CapabilityUnavailableError):
            resolve_connector(registry, DEFAULT_ACTION_CONNECTORS, kind)
    key = await h.approved(world.change("agent_version_approve"))
    report = await executor(h, registry).execute(key)
    assert (report.outcome, report.reason) == ("failed", "capability_unavailable")
    assert (await agent(world)).approval is None


async def test_enabled_registers_once_and_resolves_every_kind() -> None:
    world = await make_world()
    registry = WriteTargetRegistry()
    on = PlatformControlSettings(enabled=True)
    assert register_platform_control_target(registry, world.stores(), settings=on) is True
    assert register_platform_control_target(registry, world.stores(), settings=on) is False
    assert register_platform_control_target(registry, None, settings=on) is False
    for kind in KINDS:
        connector = resolve_connector(registry, DEFAULT_ACTION_CONNECTORS, kind, "x")
        assert connector.manifest.name == PLATFORM_CONTROL_CONNECTOR


@pytest.mark.parametrize(("value", "registered"), [(None, True), ("true", True), ("false", False)])
async def test_register_write_targets_takes_the_callers_stores(
    monkeypatch: pytest.MonkeyPatch, value: str | None, registered: bool
) -> None:
    world = await make_world()
    if value is None:
        monkeypatch.delenv("NS_PLATFORM_CONTROL_ENABLED", raising=False)
    else:
        monkeypatch.setenv("NS_PLATFORM_CONTROL_ENABLED", value)
    registry = WriteTargetRegistry()
    async with ClientLifetime() as lifetime:
        names = await register_write_targets(
            registry,
            settings=Settings(env="local", cloud=CloudName.COMMERCIAL),
            customer_id=CUSTOMER,
            lifetime=lifetime,
            foundry=FoundryWriteSettings(enabled=False),
            apim=ApimWriteSettings(enabled=False),
            platform_control=world.stores(),
        )
    assert (PLATFORM_CONTROL_CONNECTOR in names) is registered
    # Without stores nothing is registered, whatever the switch says.
    async with ClientLifetime() as lifetime:
        bare = await register_write_targets(
            WriteTargetRegistry(),
            settings=Settings(env="local", cloud=CloudName.COMMERCIAL),
            customer_id=CUSTOMER,
            lifetime=lifetime,
            foundry=FoundryWriteSettings(enabled=False),
            apim=ApimWriteSettings(enabled=False),
        )
    assert bare == ()


# -- composition with APIM publication recording ---------------------------------------------------


class FakeRecorder:
    def __init__(self) -> None:
        self.calls: list[StoredIntent] = []

    async def record(self, stored: StoredIntent) -> object:
        self.calls.append(stored)
        return None


def test_composition_picks_the_class_by_recorder() -> None:
    h = Harness()
    registry = WriteTargetRegistry()
    plain = compose_platform_control_executor(
        h.service,
        registry,
        approvals=h.approvals,
        auditor=h.auditor,
        recorder=None,
        execution_control=h.control,
        worker_id="exec-pc-1",
    )
    both = compose_platform_control_executor(
        h.service,
        registry,
        approvals=h.approvals,
        auditor=h.auditor,
        recorder=FakeRecorder(),
        execution_control=h.control,
        worker_id="exec-pc-1",
    )
    assert type(plain) is PlatformControlExecutor
    assert isinstance(both, PlatformControlPublicationExecutor)
    assert isinstance(both, apim_module.PublicationRecordingExecutor)
    assert isinstance(both, ActionExecutor)
    with pytest.raises(TypeError):
        PlatformControlExecutor(
            h.service,
            registry,
            approvals=object(),  # type: ignore[arg-type]
            execution_control=h.control,
            worker_id="w",
        )


async def test_composed_executor_binds_ids_and_keeps_publication_recording(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world, h = await make_world(), Harness()
    recorder = FakeRecorder()
    composed = compose_platform_control_executor(
        h.service,
        registry_with(world.connector),
        approvals=h.approvals,
        auditor=h.auditor,
        recorder=recorder,
        execution_control=h.control,
        worker_id="exec-pc-1",
    )
    # A platform-control intent is not a publication: executed, never recorded.
    key = await h.approved(world.change("agent_version_approve"))
    assert (await composed.execute(key)).outcome == "succeeded"
    assert recorder.calls == []
    # The post-success hand-off still runs for whatever recordable_publication accepts.
    monkeypatch.setattr(apim_module, "recordable_publication", lambda stored, table=None: True)
    second = await h.approved(world.change("enforcement_mode_change"))
    report = await composed.execute(second)
    assert report.outcome == "succeeded"
    assert [s.intent_id for s in recorder.calls] == [second.intent_id]
