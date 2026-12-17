"""PRP-112 item 4: ``gateway_policy_apply`` end to end through the real action executor.

The worker composition (``build_apim_gateway_connector``, which registers ``default_translators``)
over the in-memory APIM twin; the action service, executor and gateway registry are the shipped
in-memory implementations. Criteria 4 and 5: canary then ``all`` (each its own intent), writes in
dependency order, verify reads back, a forced verify mismatch rolls back to the captured prior
documents, ``remove`` restores, and ``check_gateway_binding`` refuses a gateway registered in
another domain. Nothing here touches a real gateway (G17 manage stays OPEN).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal

import pytest
from neurosphere_connector.write import WriteRequest, WriteTargetRegistry
from neurosphere_connector_apim_gateway import ApimGatewayConnector, ApplyRecord, InMemoryApim
from neurosphere_connector_apim_gateway.compare import normalize_xml
from neurosphere_connector_apim_gateway.enforcement import (
    VERSION_GOV_ABSENT,
    VERSION_GOV_PRESENT,
    gov_fragment_path,
)
from neurosphere_connector_apim_gateway.grants import VERSION_UNPUBLISHED, publication_names
from neurosphere_connector_apim_gateway.policy_xml import gov_includes
from neurosphere_contracts.actions.v1.action_intent import PrerequisiteResult, ProposedDiff
from neurosphere_contracts.actions.v1.target_ref import TargetRef
from neurosphere_contracts.policy.v1.enforcement_binding import EnforcementBinding
from neurosphere_contracts.policy.v1.policy_definition import PolicyDefinition
from neurosphere_core.actions import (
    ActionCaller,
    ActionService,
    DraftRequest,
    GrantTablePermissionRechecker,
    InMemoryExecutionControl,
    InMemoryIntentStore,
    IntentKey,
    RecordingActionAuditor,
)
from neurosphere_core.actions.targets import ACTION_CONNECTORS, APIM_GATEWAY_CONNECTOR
from neurosphere_core.gateway import (
    GatewayRegistration,
    InMemoryGatewayRecordStore,
    InMemoryGatewayStore,
)
from neurosphere_core.gateway.mode import evaluate_permissions
from neurosphere_core.governance.enforcement.gateway import (
    GatewayEnforcementPlan,
    OwnedProduct,
    apply_diff,
)
from neurosphere_core.governance.policy.store import StoredBinding, StoredPolicy
from neurosphere_workers.actions import ActionExecutor
from neurosphere_workers.actions.apim import build_apim_gateway_connector
from neurosphere_workers.actions.targets import GatewayEnforcementSources, check_gateway_binding

CUSTOMER = "contoso"
DOMAIN = "commercial:contoso:catalog:domain:retail"
OTHER_DOMAIN = "commercial:contoso:catalog:domain:finance"
MAKER = "commercial:contoso:entra:person:p-maker0000000001"
GW = "gw-" + "e" * 32
ARM_ID = (
    "/subscriptions/33333333-4444-4555-8666-777777777777/resourceGroups/rg-ai"
    "/providers/Microsoft.ApiManagement/service/apim-demo"
)
START = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)
BINDING_ID = "b-" + "1" * 32
BINDING_TARGET = f"commercial:{CUSTOMER}:neurosphere:enforcement_binding:{BINDING_ID}"
GRANT_1 = f"commercial:{CUSTOMER}:neurosphere:grant:g1"
GRANT_2 = f"commercial:{CUSTOMER}:neurosphere:grant:g2"
OID = "11111111-2222-4333-8444-555555555555"
FRAGMENT = gov_fragment_path(BINDING_ID)
P1 = publication_names(GRANT_1).product_policy
P2 = publication_names(GRANT_2).product_policy
KIND = "gateway_policy_apply"
POLICY_ID = "retail-models"
DEPLOY = f"commercial:{CUSTOMER}:foundry:model_deployment:chat-prod"


class Sources:
    """The PRP-105 policy and binding stores as the executor reads them (one binding, one policy).

    ``mode`` is the binding's current mode: the test flips it the way an approved
    ``enforcement_mode_change`` would.
    """

    def __init__(self) -> None:
        self.mode = "enforce"
        self.deployments = [DEPLOY]

    async def get(self, customer_id: str, binding_id: str) -> StoredBinding | None:
        if customer_id != CUSTOMER or binding_id != BINDING_ID:
            return None
        body = EnforcementBinding.model_validate(
            {
                "schema_version": "1.2.0",
                "binding_id": BINDING_ID,
                "cloud": "commercial",
                "customer_id": CUSTOMER,
                "domain_id": DOMAIN,
                "policy_id": POLICY_ID,
                "point": "gateway",
                "target": None,
                "mode": self.mode,
                "state": "pending",
            }
        )
        return StoredBinding(binding=body, etag="etag-1", version=1)

    async def versions(
        self, customer_id: str, policy_id: str, *, limit: int = 100
    ) -> list[StoredPolicy]:
        if customer_id != CUSTOMER or policy_id != POLICY_ID:
            return []
        definition = PolicyDefinition.model_validate(
            {
                "schema_version": "1.2.0",
                "policy_id": POLICY_ID,
                "policy_version": 1,
                "previous_version": None,
                "cloud": "commercial",
                "customer_id": CUSTOMER,
                "domain_id": DOMAIN,
                "display_name": "Retail models",
                "document_url": None,
                "status": "published",
                "mode": "audit",
                "severity": "medium",
                "rules": [
                    {
                        "rule_id": "model-allow",
                        "kind": "model_allow_list",
                        "severity": None,
                        "applies_to": {
                            "entity_types": [],
                            "tags": [],
                            "environments": [],
                            "entity_ids": [],
                        },
                        "params": {
                            "allowed_models": [],
                            "allowed_deployment_ids": list(self.deployments),
                        },
                    }
                ],
                "content_sha256": "sha256:" + "ab" * 32,
                "created_by": f"commercial:{CUSTOMER}:entra:person:p-" + "1" * 64,
                "created_at": "2026-11-01T10:00:00Z",
                "published_at": "2026-11-02T10:00:00Z",
                "published_intent_id": "00000001-0000-4000-8000-000000000001",
                "published_audit_id": "00000002-0000-4000-8000-000000000002",
            }
        )
        return [StoredPolicy(policy=definition, etag="etag-p")]


def test_the_kind_maps_to_apim_without_a_target_kind_override() -> None:
    assert ACTION_CONNECTORS[KIND] == APIM_GATEWAY_CONNECTOR


def _registration(domain: str = DOMAIN) -> GatewayRegistration:
    return GatewayRegistration.model_validate(
        {
            "id": GW,
            "customer_id": CUSTOMER,
            "domain_id": domain,
            "cloud": "commercial",
            "arm_resource_id": ARM_ID,
            "name": "apim-demo",
            "tier": "standard_v2",
            "mode": "manage",
            "mode_changed_by": "pn-switch",
            "mode_changed_at": START,
            "mode_revision": 1,
            "preflight": evaluate_permissions(
                [{"actions": ["Microsoft.ApiManagement/service/*"]}], now=START
            ),
            "created_at": START,
            "updated_at": START,
            "registered_by": "pn-admin",
        }
    )


class World:
    def __init__(self, domain: str = DOMAIN) -> None:
        self.apim = InMemoryApim()
        self.apim.seed("apis/llm", {"displayName": "LLM", "path": "llm"})
        self.store = InMemoryGatewayStore()
        self.records: InMemoryGatewayRecordStore[ApplyRecord] = InMemoryGatewayRecordStore(
            ApplyRecord
        )
        self.domain = domain
        self.connector: ApimGatewayConnector | None = None
        self.intents = InMemoryIntentStore()
        self.rechecker = GrantTablePermissionRechecker()
        self.rechecker.grant(MAKER, CUSTOMER, DOMAIN, "action.execute")
        self.control = InMemoryExecutionControl()
        self.sources = Sources()
        self.wired: GatewayEnforcementSources | None = GatewayEnforcementSources(
            policies=self.sources, bindings=self.sources
        )
        self.auditor = RecordingActionAuditor()
        self.service = ActionService(
            self.intents,
            auditor=self.auditor,
            rechecker=self.rechecker,
            execution_control=self.control,
            clock=lambda: START,
        )
        self.registry = WriteTargetRegistry()
        self._keys = iter(range(1, 1000))

    async def start(self) -> None:
        saved = await self.store.create(_registration(self.domain))
        connector = build_apim_gateway_connector(
            saved, self.apim, store=self.store, records=self.records, clock=lambda: START
        )
        assert isinstance(connector, ApimGatewayConnector)
        self.connector = connector
        self.registry.register(connector)

    @property
    def conn(self) -> ApimGatewayConnector:
        assert self.connector is not None
        return self.connector

    def executor(self) -> ActionExecutor:
        return ActionExecutor(
            self.service,
            self.registry,
            execution_control=self.control,
            worker_id="exec-1",
            action_connectors=dict(ACTION_CONNECTORS),
            clock=lambda: START,
            gateways=self.store,
            gateway_enforcement=self.wired,
        )

    async def publish(self, grant: str) -> str:
        from neurosphere_contracts.actions.v1.action_intent import PatchOperation

        value = {
            "gateway_id": GW,
            "api_id": "llm",
            "access": "subscription",
            "principal_kind": "application",
            "principal_object_id": OID,
            "tokens_per_minute": 5000,
        }
        req = WriteRequest(
            target=TargetRef(canonical_id=grant, entity_type="grant"),
            target_version=VERSION_UNPUBLISHED,
            proposed_diff=ProposedDiff(
                format="json_patch",
                operations=[PatchOperation(op="add", path="/publication", value=value)],
            ),
        )
        planned = await self.conn.dry_run(req)
        reviewed = req.model_copy(update={"proposed_diff": planned.planned_diff})
        result = await self.conn.apply(reviewed)
        assert result.rollback_token is not None
        return result.rollback_token

    async def run(self, plan: GatewayEnforcementPlan, version: str) -> tuple[Any, IntentKey]:
        """Draft through confirm (the connector's dry-run diff), then one executor pass."""
        request = WriteRequest(
            target=TargetRef(canonical_id=BINDING_TARGET, entity_type="enforcement_binding"),
            target_version=version,
            proposed_diff=apply_diff(plan),
        )
        planned = (await self.conn.dry_run(request)).planned_diff
        key = await self._executing(version, planned)
        report = await self.executor().execute(key)
        return report, key

    async def _executing(self, version: str, diff: ProposedDiff) -> IntentKey:
        who = ActionCaller.model_validate(
            {
                "principal_id": MAKER,
                "actor": {
                    "principal_pseudonym": "p-maker01",
                    "principal_kind": "user",
                    "on_behalf_of": None,
                },
                "scope_hash": "sha256:" + "a" * 64,
                "correlation_id": "corr-gov-0001",
                "channel": "rest",
            }
        )
        draft = DraftRequest.model_validate(
            {
                "action_kind": KIND,
                "target": {"canonical_id": BINDING_TARGET, "entity_type": "enforcement_binding"},
                "target_version": version,
                "proposed_diff": diff.model_dump(mode="json", by_alias=True, exclude_unset=True),
                "evidence": [],
                "idempotency_key": "gov-exec-" + f"{next(self._keys):08d}",
                "channel": "rest",
            }
        )
        drafted = await self.service.draft(who, draft, customer_id=CUSTOMER, domain_id=DOMAIN)
        check = PrerequisiteResult.model_validate(
            {
                "check_id": "actor_permission",
                "status": "passed",
                "detail": None,
                "evaluated_at": "2026-12-17T12:00:00Z",
                "evidence_ids": [],
            }
        )
        validated = await self.service.record_validation(drafted.stored.key, who, [check])
        presented = await self.service.present_confirmation(validated.key, who)
        bound = presented.intent.confirmation_hash
        assert bound is not None
        confirmed = await self.service.confirm(
            presented.key,
            who,
            confirmation_hash=bound.root,
            current_target_version=presented.intent.target_version,
            requires_approval=False,
            advisory=False,
        )
        return confirmed.key


def _plan(
    products: list[tuple[str, str]],
    *,
    stage: Literal["apply", "remove"] = "apply",
    rollout: Literal["canary", "all"] = "canary",
    records: tuple[str, ...] = (),
) -> GatewayEnforcementPlan:
    return GatewayEnforcementPlan(
        binding_id=BINDING_ID,
        binding_target=BINDING_TARGET,
        policy_id=POLICY_ID,
        policy_version=1,
        gateway_id=GW,
        stage=stage,
        rollout=rollout,
        products=tuple(OwnedProduct(grant_id=g, apply_record=r) for g, r in sorted(products)),
        allowed_deployment_ids=(DEPLOY,),
        allowed_deployments=("chat-prod",),
        records=records,
    )


def _policy(world: World, name: str) -> str:
    return str(world.apim.resources[name][0]["value"])


async def _token(world: World, key: IntentKey) -> str:
    stored = await world.service.get(key)
    assert stored.execution is not None and stored.execution.apply_result is not None
    return str(stored.execution.apply_result["rollback_token"])


async def test_canary_then_all_then_remove_through_the_executor() -> None:
    world = World()
    await world.start()
    r1 = await world.publish(GRANT_1)
    r2 = await world.publish(GRANT_2)
    before = {P1: _policy(world, P1), P2: _policy(world, P2)}

    world.apim.calls.clear()
    report, canary_key = await world.run(_plan([(GRANT_1, r1)]), VERSION_GOV_ABSENT)
    assert (report.outcome, report.state) == ("succeeded", "succeeded")
    puts = [c.path for c in world.apim.writes() if c.method == "PUT"]
    assert puts == [FRAGMENT, P1]
    assert gov_includes(_policy(world, P1)) != []
    assert gov_includes(_policy(world, P2)) == []
    canary = await world.service.get(canary_key)
    assert canary.execution is not None and canary.execution.verify_matched is True

    canary_token = await _token(world, canary_key)
    widen = _plan([(GRANT_1, r1), (GRANT_2, r2)], rollout="all", records=(canary_token,))
    report, all_key = await world.run(widen, VERSION_GOV_PRESENT)
    assert report.outcome == "succeeded"
    assert gov_includes(_policy(world, P2)) != []

    # The second approval of the pair: remove needs the binding back in audit.
    world.sources.mode = "audit"
    remove = _plan(
        [], stage="remove", rollout="all", records=(canary_token, await _token(world, all_key))
    )
    report, _ = await world.run(remove, VERSION_GOV_PRESENT)
    assert report.outcome == "succeeded"
    assert FRAGMENT not in world.apim.resources
    for name, xml in before.items():
        assert normalize_xml(_policy(world, name)) == normalize_xml(xml)


async def test_forced_verify_mismatch_rolls_back_through_the_executor() -> None:
    world = World()
    await world.start()
    r1 = await world.publish(GRANT_1)
    before = _policy(world, P1)

    def tamper(method: str, path: str) -> None:
        # Just before the last write (the product policy), the fragment changes under the same
        # ETag: verify reads it back, finds a mismatch, and the executor rolls back.
        if method == "PUT" and path == P1 and FRAGMENT in world.apim.resources:
            props, etag = world.apim.resources[FRAGMENT]
            world.apim.resources[FRAGMENT] = ({**props, "value": "<fragment />"}, etag)

    world.apim.before = tamper
    report, key = await world.run(_plan([(GRANT_1, r1)]), VERSION_GOV_ABSENT)
    world.apim.before = None
    assert report.outcome == "rolled_back"
    stored = await world.service.get(key)
    assert stored.execution is not None
    assert stored.execution.verify_matched is False
    assert stored.execution.rolled_back is True
    assert FRAGMENT not in world.apim.resources
    assert normalize_xml(_policy(world, P1)) == normalize_xml(before)


async def test_check_gateway_binding_refuses_a_gateway_of_another_domain() -> None:
    world = World(domain=OTHER_DOMAIN)
    await world.start()
    with pytest.raises(Exception) as exc:
        await check_gateway_binding(world.conn, world.store, customer_id=CUSTOMER, domain_id=DOMAIN)
    assert getattr(exc.value, "reason", None) == "gateway_domain_mismatch"


async def test_the_executor_refuses_the_intent_on_a_gateway_of_another_domain() -> None:
    world = World(domain=OTHER_DOMAIN)
    await world.start()
    world.apim.seed(
        P1, {"format": "rawxml", "value": "<policies><inbound><base /></inbound></policies>"}
    )
    plan = _plan([(GRANT_1, "apply-1")])
    request = WriteRequest(
        target=TargetRef(canonical_id=BINDING_TARGET, entity_type="enforcement_binding"),
        target_version=VERSION_GOV_ABSENT,
        proposed_diff=apply_diff(plan),
    )
    key = await world._executing(VERSION_GOV_ABSENT, request.proposed_diff)  # pyright: ignore[reportPrivateUsage]
    world.apim.calls.clear()
    report = await world.executor().execute(key)
    assert report.outcome == "failed"
    assert report.reason == "gateway_domain_mismatch"
    assert world.apim.writes() == []


# -- the binding is re-read at execution (PRP-112 review blocker) ---------------------------


async def _approved(world: World, plan: GatewayEnforcementPlan, version: str) -> IntentKey:
    """An intent through confirm with the connector's own dry-run diff, not yet executed."""
    request = WriteRequest(
        target=TargetRef(canonical_id=BINDING_TARGET, entity_type="enforcement_binding"),
        target_version=version,
        proposed_diff=apply_diff(plan),
    )
    planned = (await world.conn.dry_run(request)).planned_diff
    return await world._executing(version, planned)  # pyright: ignore[reportPrivateUsage]


async def _refused(world: World, key: IntentKey, reason: str) -> None:
    world.apim.calls.clear()
    before = {path: value for path, value in world.apim.resources.items()}
    report = await world.executor().execute(key)
    assert (report.outcome, report.reason) == ("failed", reason)
    assert world.apim.writes() == []
    assert world.apim.resources == before, "the twin changed"
    stored = await world.service.get(key)
    assert stored.state == "failed"
    assert any(e.reason == reason for e in world.auditor.events), "the refusal was not audited"


async def test_a_hand_built_allow_list_is_refused_at_execution() -> None:
    """Path A: a plan whose allow-list is not the published policy's never writes."""
    world = World()
    await world.start()
    r1 = await world.publish(GRANT_1)
    forged = _plan([(GRANT_1, r1)]).model_copy(
        update={
            "allowed_deployment_ids": (
                f"commercial:{CUSTOMER}:foundry:model_deployment:anything-goes",
            ),
            "allowed_deployments": ("anything-goes",),
        }
    )
    key = await _approved(world, forged, VERSION_GOV_ABSENT)
    await _refused(world, key, "policy_mismatch")


async def test_a_hand_built_plan_for_a_binding_in_audit_is_refused_at_execution() -> None:
    """Path A: one approval of the apply cannot stand in for the enforce mode change."""
    world = World()
    await world.start()
    r1 = await world.publish(GRANT_1)
    world.sources.mode = "audit"
    key = await _approved(world, _plan([(GRANT_1, r1)]), VERSION_GOV_ABSENT)
    await _refused(world, key, "binding_not_enforce")


async def test_a_binding_back_in_audit_after_approval_is_refused_at_execution() -> None:
    """Path B: the binding returns to audit between approval and execution."""
    world = World()
    await world.start()
    r1 = await world.publish(GRANT_1)
    key = await _approved(world, _plan([(GRANT_1, r1)]), VERSION_GOV_ABSENT)
    world.sources.mode = "audit"
    await _refused(world, key, "binding_not_enforce")
    assert FRAGMENT not in world.apim.resources


async def test_a_remove_while_the_binding_is_enforced_is_refused_at_execution() -> None:
    world = World()
    await world.start()
    r1 = await world.publish(GRANT_1)
    report, canary_key = await world.run(_plan([(GRANT_1, r1)]), VERSION_GOV_ABSENT)
    assert report.outcome == "succeeded"
    world.sources.mode = "audit"
    remove = _plan([], stage="remove", rollout="all", records=(await _token(world, canary_key),))
    key = await _approved(world, remove, VERSION_GOV_PRESENT)
    world.sources.mode = "enforce"
    await _refused(world, key, "binding_still_enforced")
    assert FRAGMENT in world.apim.resources


async def test_without_the_policy_stores_the_kind_fails_closed() -> None:
    world = World()
    await world.start()
    r1 = await world.publish(GRANT_1)
    key = await _approved(world, _plan([(GRANT_1, r1)]), VERSION_GOV_ABSENT)
    world.wired = None
    await _refused(world, key, "gateway_lookup_unconfigured")
