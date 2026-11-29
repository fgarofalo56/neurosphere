"""REST, copilot-style ActionApi and the real MCP tool share store and worker execution."""

import pytest
from neurosphere_api.actions.models import DraftIntentBody
from neurosphere_api.actions.service import ActionApi
from neurosphere_api.authz.state import STATE_ATTRIBUTE
from neurosphere_api.mcp.server.tools import DraftActionArgs, StatePorts, _action_specs
from neurosphere_contracts.catalog.v1.agent_version import AgentVersion
from neurosphere_core.actions import IntentKey
from neurosphere_core.actions.platform_control import agent_version_target, build_approve_diff
from neurosphere_workers.actions.platform_control import PlatformControlExecutor
from runtime_planes.planes_helpers import ALICE, BOB, FINANCE  # pyright: ignore[reportMissingImports]

from .test_write_targets_builder import _agent_version_doc, compose_stack, executor_scope


@pytest.fixture(autouse=True)
def channel_environment(monkeypatch):
    from . import test_write_targets_builder as support

    support._env.__wrapped__(monkeypatch)  # pyright: ignore[reportAttributeAccessIssue]


async def test_three_channels_share_store_connector_and_worker_executor():
    stack = compose_stack()
    entities = []
    for channel in ("rest", "chat", "mcp"):
        raw = _agent_version_doc().model_dump(mode="json")
        raw["id"] = raw["id"] + "-" + channel
        entity = await stack.catalog.create_entity(
            executor_scope(), AgentVersion.model_validate(raw)
        )
        assert isinstance(entity, AgentVersion)
        entities.append(entity)
    with stack.composed.client() as client:
        authz = getattr(stack.app.state, STATE_ATTRIBUTE)
        claims = await authz.authenticator.authenticate(stack.composed.auth(ALICE)["Authorization"])
        scope = (await authz.scope_source.derive(claims)).scope
        plane = stack.action_plane()
        api = ActionApi(plane)
        for channel, entity in zip(("rest", "chat", "mcp"), entities, strict=True):
            key = "synthetic-channel-item-five-" + channel
            body = DraftIntentBody(
                action_kind="agent_version_approve",
                target=agent_version_target(entity),
                target_version=entity.etag.root,
                proposed_diff=build_approve_diff("draft"),
                idempotency_key=key,
                channel=channel,
            )
            if channel == "rest":
                response = client.post(
                    f"/api/v1/catalog/approvals/domains/{FINANCE}/agent-versions/{entity.id}/submit",
                    json={"idempotency_key": key},
                    headers=stack.composed.auth(ALICE),
                )
                assert response.status_code == 201, response.text
            elif channel == "chat":
                await api.draft(scope, FINANCE, body, "corr-channel-item-five")
            else:
                specs = _action_specs(StatePorts(stack.app), "corr-channel-item-five", plane.now)
                tool = next(s for s in specs if s.name == "draft_action")
                await tool.handler(
                    scope,
                    DraftActionArgs(
                        action_kind=body.action_kind,
                        target=body.target,
                        target_version=body.target_version,
                        proposed_diff=body.proposed_diff,
                        idempotency_key=key,
                    ),
                )
        page = await plane.intents.list(scope.customer_id, FINANCE, limit=100)
        assert len(page.items) == 3
        assert {s.intent.channel for s in page.items} == {"rest", "chat", "mcp"}
        connectors = [plane.connector_for(s.intent.action_kind, FINANCE) for s in page.items]
        assert all(c is connectors[0] for c in connectors)
        from neurosphere_connector.write import WriteTargetRegistry
        from neurosphere_core.actions.platform_control import InMemoryPriorStateStore
        from neurosphere_workers.actions.platform_control import PlatformControlStores

        governance = stack.governance()
        registry = WriteTargetRegistry()
        registry.register(
            PlatformControlStores(
                policies=governance.policies,
                bindings=governance.bindings,
                lifecycle=governance.lifecycle,
                capture_policies=stack.capture,
                catalog=stack.catalog,
                snapshots=InMemoryPriorStateStore(),
                audit=plane.audit,
                scopes=stack.scopes,
                deployment_cloud="commercial",
            ).build()
        )
        worker = PlatformControlExecutor(
            plane.actions,
            registry,
            approvals=plane.hitl,
            execution_control=plane.control,
            worker_id="approval-item-five",
        )
        for stored in page.items:
            intent_id = stored.intent.intent_id.root
            url = f"/api/v1/actions/domains/{FINANCE}/intents/{intent_id}"
            validated = client.post(url + "/validate", headers=stack.composed.auth(ALICE))
            assert validated.status_code == 200, validated.text
            assert validated.json()["intent"]["state"] == "validated"
            presented = client.post(url + "/confirmation", headers=stack.composed.auth(ALICE))
            assert presented.status_code == 200, presented.text
            bound_hash = presented.json()["intent"]["confirmation_hash"]
            confirmed = client.post(
                url + "/confirm",
                json={"confirmation_hash": bound_hash},
                headers=stack.composed.auth(ALICE),
            )
            assert confirmed.status_code == 200, confirmed.text
            assert confirmed.json()["intent"]["state"] == "awaiting_approval"
            own = client.post(
                url + "/decisions",
                json={
                    "decision": "approved",
                    "reason": "Synthetic review",
                    "confirmation_hash": bound_hash,
                },
                headers=stack.composed.auth(ALICE),
            )
            assert own.status_code == 403
            approved = client.post(
                url + "/decisions",
                json={
                    "decision": "approved",
                    "reason": "Synthetic review",
                    "confirmation_hash": bound_hash,
                },
                headers=stack.composed.auth(BOB),
            )
            assert approved.status_code == 200, approved.text
            report = await worker.execute(IntentKey(scope.customer_id, FINANCE, intent_id))
            assert report.outcome == "succeeded", report
            entity = await stack.catalog.get_entity(scope, stored.intent.target.canonical_id)
            assert isinstance(entity, AgentVersion)
            assert entity.approval is not None and entity.approval.state.root == "approved"
            assert entity.approval.audit_id is not None
            assert entity.lifecycle_status.root == "active"
