"""Real executor boundaries; evidence describes NeuroSphere state, never external effects."""

import json

import pytest
from neurosphere_connector.write import WriteRequest, WriteTargetRegistry
from neurosphere_core.audit import domain_audit_chain_id
from neurosphere_core.errors import ForbiddenError
from neurosphere_workers.actions.platform_control import PlatformControlExecutor

from .pc_security_support import worker


async def snapshot(world):
    return (
        await world.catalog.get_entity(world.scope, world.agent.id),
        await world.policies.get(worker.CUSTOMER, worker.PUBLISH_POLICY, version=1),
        await world.capture.get(worker.CAPTURE_ID, customer_id=worker.CUSTOMER),
        await world.bindings.get(worker.CUSTOMER, world.binding.binding.binding_id.root),
    )


def executor(harness, connector):
    registry = WriteTargetRegistry()
    registry.register(connector)
    return PlatformControlExecutor(
        harness.service,
        registry,
        approvals=harness.approvals,
        execution_control=harness.control,
        worker_id="synthetic-security-executor",
    )


@pytest.mark.parametrize("kind", worker.KINDS)
@pytest.mark.parametrize("failure", ["viewer", "wrong_domain", "expired", "unavailable"])
async def test_worker_own_scope_fails_closed_for_every_kind(kind, failure):
    world = await worker.make_world()
    harness = worker.Harness()
    key = await harness.approved(world.change(kind))
    before = await snapshot(world)
    if failure == "viewer":
        world.scopes.scope = worker.make_scope(role="viewer")
    elif failure == "wrong_domain":
        world.scopes.scope = worker.make_scope((worker.OTHER_DOMAIN,))
    elif failure == "expired":
        from neurosphere_contracts.scope.v1.identity_scope import IdentityScope as ContractScope
        from neurosphere_core.scope import IdentityScope

        payload = world.scope.to_contract().model_dump(mode="json")
        payload["roles"][0]["expires_at"] = "2026-01-02T00:00:00Z"
        world.scopes.scope = IdentityScope._from_verified_contract(
            ContractScope.model_validate(payload)
        )
    else:
        world.scopes.error = RuntimeError("synthetic identity unavailable")
    report = await executor(harness, world.connector).execute(key)
    assert report.outcome == ("deferred" if failure == "unavailable" else "failed")
    assert report.reason in (
        "worker_scope_denied",
        "worker_scope_unavailable",
        "platform_target_not_found",
    )
    assert await snapshot(world) == before


@pytest.mark.parametrize("kind", worker.KINDS)
@pytest.mark.parametrize("deployment_cloud", ["commercial", "government"])
async def test_every_handler_refuses_cross_cloud_before_writing(
    kind, deployment_cloud, monkeypatch
):
    # The shared world builder derives scope, stored targets and approval actors from these
    # constants. Keep all of them in the deployment cloud so scope denial cannot mask a
    # missing target-cloud check. monkeypatch restores the helper after each parameter case.
    for field in ("CLOUD", "DOMAIN", "OTHER_DOMAIN", "MAKER_ID", "APPROVER_ID"):
        value = getattr(worker, field)
        monkeypatch.setattr(worker, field, value.replace("commercial", deployment_cloud, 1))
    agent_version_doc = worker.agent_version_doc

    def cloud_agent_version_doc():
        document = agent_version_doc().model_dump(mode="json")
        document["cloud"] = deployment_cloud
        return worker.AgentVersion.model_validate(document)

    monkeypatch.setattr(worker, "agent_version_doc", cloud_agent_version_doc)
    world = await worker.make_world(worker.make_scope((worker.DOMAIN,)))
    assert world.scope.cloud == deployment_cloud
    change = world.change(kind)
    assert change.target.canonical_id.startswith(deployment_cloud + ":")
    target_cloud = "government" if deployment_cloud == "commercial" else "commercial"
    target = change.target.model_copy(
        update={
            "canonical_id": change.target.canonical_id.replace(
                deployment_cloud + ":", target_cloud + ":", 1
            )
        }
    )
    stores = world.stores()
    connector = worker.build_platform_control_target(
        **{
            **{field: getattr(stores, field) for field in stores.__dataclass_fields__},
            "deployment_cloud": deployment_cloud,
        }
    )
    before = await snapshot(world)
    with pytest.raises(ForbiddenError) as caught:
        await connector.dry_run(
            WriteRequest(
                target=target,
                target_version=change.target_version,
                proposed_diff=change.diff,
            )
        )
    assert caught.value.reason == "cloud_boundary_mismatch"
    assert await snapshot(world) == before

    planned = await connector.dry_run(
        WriteRequest(
            target=change.target,
            target_version=change.target_version,
            proposed_diff=change.diff,
        )
    )
    assert planned.evidence["effect"] == "neurosphere_state"
    harness = worker.Harness()
    key = await harness.approved(change)
    report = await executor(harness, connector).execute(key)
    assert report.outcome == "succeeded"
    stored = await harness.current(key)
    assert stored.execution.verify_matched is True
    assert await snapshot(world) != before


@pytest.mark.parametrize("kind", worker.KINDS)
async def test_no_bound_executed_approval_cannot_write_any_governed_field(kind):
    world = await worker.make_world()
    change = world.change(kind)
    before = await snapshot(world)
    request = WriteRequest(
        target=change.target, target_version=change.target_version, proposed_diff=change.diff
    )
    with pytest.raises(Exception) as caught:
        await world.connector.apply(request)
    assert getattr(caught.value, "reason", None) == "intent_evidence_required"
    assert await snapshot(world) == before
    harness = worker.Harness()
    key = await harness.approved(change, record=False)
    report = await executor(harness, world.connector).execute(key)
    assert report.outcome == "failed"
    assert await snapshot(world) == before


@pytest.mark.parametrize("kind", worker.KINDS)
async def test_executed_path_stamps_state_and_labels_without_payload_content(kind):
    world = await worker.make_world()
    harness = worker.Harness()
    change = world.change(kind)
    planned = await world.connector.dry_run(
        WriteRequest(
            target=change.target,
            target_version=change.target_version,
            proposed_diff=change.diff,
        )
    )
    assert planned.evidence["effect"] == "neurosphere_state"
    key = await harness.approved(change)
    report = await executor(harness, world.connector).execute(key)
    assert report.outcome == "succeeded"
    stored = await harness.current(key)
    assert stored.execution.verify_matched is True
    if kind.startswith("agent_version_"):
        entity = (await snapshot(world))[0]
        assert entity.approval.intent_id.root == key.intent_id
    records = await world.audit.read_range(
        domain_audit_chain_id(worker.CUSTOMER, worker.DOMAIN), start=0, limit=100
    )
    text = json.dumps([r.model_dump(mode="json") for r in records])
    assert "effect=neurosphere_state" in text
    for prohibited in (
        "detector_matches",
        "prompt_content",
        "response_content",
        "external system changed",
    ):
        assert prohibited not in text
