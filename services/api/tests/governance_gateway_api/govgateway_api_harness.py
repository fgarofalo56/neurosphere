"""Harness for the gateway enforcement API tests (PRP-112 item 5). Offline, synthetic data.

The governance policy composition (real authz and governance builders, in-memory stores; see
``govpolicy_api_harness``) plus: the gateway registry with one FINANCE gateway, the REAL APIM
write connector over ``InMemoryApim`` with the production translators as the ``apim-gateway``
write target (the API only calls ``dry_run``), the in-memory catalog holding grants published on
that gateway (published through the connector itself, so ownership is a real apply record), and
a ``model_allow_list`` policy published through the lifecycle (which creates the bindings).

``execute`` does what the executor worker does after approval: apply, verify, mark succeeded.
"""

from __future__ import annotations

import asyncio
import itertools
import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

import httpx
import pytest
from govpolicy_api_harness import (  # pyright: ignore[reportMissingImports]
    ANALYST,
    FINANCE,
    STEWARD,
    STEWARD_2,
    GovWorld,
    compose_governance,
    pid,
)
from neurosphere_api.actions import configure_action_plane
from neurosphere_api.gateway import GatewayPlane, GatewaySettings, configure_gateway_plane
from neurosphere_api.governance.policy import GovernancePolicyPlane
from neurosphere_connector.write import WriteRequest, WriteTargetRegistry
from neurosphere_connector_apim_gateway import (
    ApimGatewayConnector,
    ApplyRecord,
    GatewayModeHandler,
    GatewayRef,
    InMemoryApim,
    default_translators,
)
from neurosphere_connector_apim_gateway.grants import (
    PUBLICATION_PATH,
    VERSION_UNPUBLISHED,
    publication_names,
)
from neurosphere_contracts.actions.v1.action_intent import PatchOperation, ProposedDiff
from neurosphere_contracts.actions.v1.action_state import ActionState
from neurosphere_contracts.actions.v1.target_ref import TargetRef
from neurosphere_core.actions import (
    ActionService,
    ExecutionRecord,
    InMemoryExecutionControl,
    InMemoryIntentStore,
    RecordingActionAuditor,
)
from neurosphere_core.catalog.repo.documents import parse_entity
from neurosphere_core.cloud import CloudProfile
from neurosphere_core.cloud.profile import CloudName
from neurosphere_core.gateway import (
    GatewayRegistration,
    InMemoryGatewayRecordStore,
    InMemoryGatewayStore,
)
from neurosphere_core.gateway.mode import GatewayModeSwitch, evaluate_permissions
from neurosphere_core.governance.policy.store import StoredBinding
from neurosphere_core.scope import IdentityScope

__all__ = [
    "ANALYST",
    "BASE",
    "DEPLOYMENT",
    "FINANCE",
    "GATEWAY_ID",
    "GRANT_1",
    "GRANT_2",
    "POLICY_ID",
    "STEWARD",
    "STEWARD_2",
    "GatewayWorld",
]

BASE: Final = "/api/v1/governance/enforcement/gateway"
CUSTOMER: Final = "contoso"
GATEWAY_ID: Final = "gw-" + "e" * 32
RID: Final = (
    "/subscriptions/33333333-4444-4555-8666-777777777777/resourceGroups/rg-ai"
    "/providers/Microsoft.ApiManagement/service/apim-demo"
)
T0: Final = datetime(2027, 1, 10, 12, 0, tzinfo=UTC)
POLICY_ID: Final = "finance-models"
DEPLOYMENT: Final = "commercial:contoso:foundry:model_deployment:eastus2/chat-prod"
GRANT_1: Final = "commercial:contoso:neurosphere:grant:finance/analyst-gpt-4o"
GRANT_2: Final = "commercial:contoso:neurosphere:grant:finance/support-gpt-4o"
OID: Final = "11111111-2222-4333-8444-555555555555"
_EXAMPLE: Final = (
    Path(__file__).resolve().parents[4]
    / "packages/contracts/schemas/catalog/v1/examples/valid"
    / "grant.user-model-deployment-token-limits.json"
)


def _ids(prefix: str) -> Callable[[], str]:
    counter = itertools.count(1)
    return lambda: f"{prefix}-{next(counter):012d}"


def registration(*, mode: str = "manage", cloud: str = "commercial") -> GatewayRegistration:
    allowed = [{"actions": ["Microsoft.ApiManagement/service/*"], "notActions": []}]
    extra: dict[str, Any] = (
        {
            "mode": "manage",
            "mode_changed_by": "pn-earlier",
            "mode_changed_at": T0,
            "mode_revision": 1,
            "preflight": evaluate_permissions(allowed, now=T0),
        }
        if mode == "manage"
        else {}
    )
    return GatewayRegistration.model_validate(
        {
            "id": GATEWAY_ID,
            "customer_id": CUSTOMER,
            "domain_id": FINANCE,
            "cloud": cloud,
            "arm_resource_id": RID,
            "name": "apim-demo",
            "tier": "standard_v2",
            "created_at": T0,
            "updated_at": T0,
            "registered_by": "pn-admin",
            **extra,
        }
    )


def allow_rule() -> dict[str, Any]:
    return {
        "rule_id": "model-allow",
        "kind": "model_allow_list",
        "severity": None,
        "applies_to": {"entity_types": [], "tags": [], "environments": [], "entity_ids": []},
        "params": {
            "allowed_models": [{"model_name": "gpt-4o"}],
            "allowed_deployment_ids": [DEPLOYMENT],
        },
    }


@dataclass
class GatewayWorld:
    gov: GovWorld
    apim: InMemoryApim
    connector: ApimGatewayConnector
    gateways: InMemoryGatewayStore
    records: Any
    catalog: Any

    # -- HTTP ----------------------------------------------------------------------------------

    def call(self, method: str, who: str | None, path: str, **kwargs: Any) -> httpx.Response:
        headers = dict(kwargs.pop("headers", {}) or {})
        if who is not None:
            headers.update(self.gov.auth(who))
        return self.gov.client.request(method, BASE + path, headers=headers, **kwargs)

    def bindings_path(self, domain: str = FINANCE) -> str:
        return f"/domains/{domain}/bindings"

    def apply(
        self, who: str | None, binding_id: str, *, rollout: str = "canary", key: str, **extra: Any
    ) -> httpx.Response:
        body = {"rollout": rollout, "gateway_id": GATEWAY_ID, "idempotency_key": key, **extra}
        return self.call("POST", who, f"{self.bindings_path()}/{binding_id}/apply", json=body)

    def remove(self, who: str | None, binding_id: str, *, key: str) -> httpx.Response:
        body = {"gateway_id": GATEWAY_ID, "idempotency_key": key}
        return self.call("POST", who, f"{self.bindings_path()}/{binding_id}/remove", json=body)

    def record(self, who: str | None, binding_id: str, intent_id: str) -> httpx.Response:
        path = f"{self.bindings_path()}/{binding_id}/record"
        return self.call("POST", who, path, json={"intent_id": intent_id})

    def check(self, who: str | None, binding_id: str) -> httpx.Response:
        return self.call("POST", who, f"{self.bindings_path()}/{binding_id}/check", json={})

    # -- state ---------------------------------------------------------------------------------

    @property
    def plane(self) -> GovernancePolicyPlane:
        return self.gov.plane

    def run(self, coro: Any) -> Any:
        return asyncio.run(coro)

    def gateway_binding(self) -> StoredBinding:
        found = self.run(self.plane.bindings.list(CUSTOMER, point="gateway", policy_id=POLICY_ID))
        assert len(found) == 1, found
        return found[0]  # type: ignore[no-any-return]

    def set_mode(self, mode: str) -> StoredBinding:
        """What PRP-108's ``enforcement_mode_change`` handler does after approval."""
        stored = self.gateway_binding()
        return self.run(
            self.plane.bindings.set_mode(
                CUSTOMER,
                stored.binding.binding_id.root,
                mode,  # type: ignore[arg-type]
                if_match=stored.etag,
                updated_by=pid(STEWARD),
            )
        )

    def publish_grant(self, grant: str) -> str:
        """Publish ``grant`` on the gateway through the connector and record it in the catalog."""

        async def run() -> str:
            value = {
                "gateway_id": GATEWAY_ID,
                "api_id": "llm",
                "access": "subscription",
                "principal_kind": "application",
                "principal_object_id": OID,
                "tokens_per_minute": 5000,
            }
            request = WriteRequest(
                target=TargetRef(canonical_id=grant, entity_type="grant"),
                target_version=VERSION_UNPUBLISHED,
                proposed_diff=ProposedDiff(
                    format="json_patch",
                    operations=[PatchOperation(op="add", path=PUBLICATION_PATH, value=value)],
                ),
            )
            planned = await self.connector.dry_run(request)
            reviewed = request.model_copy(update={"proposed_diff": planned.planned_diff})
            applied = await self.connector.apply(reviewed)
            record = str(applied.rollback_token)
            names = publication_names(grant)
            doc = json.loads(_EXAMPLE.read_text(encoding="utf-8"))
            doc.update(
                id=grant,
                domain_id=FINANCE,
                attributes={
                    "apim_published": True,
                    "apim_gateway_id": GATEWAY_ID,
                    "apim_ownership": "recorded",
                    "apim_apply_record": record,
                    "apim_created": ",".join([names.product_policy, names.product]),
                },
            )
            scope = await self.gov.scope_of(STEWARD)
            await self.catalog.create_entity(scope, parse_entity(doc))
            return record

        return self.run(run())

    def execute(self, intent_id: str) -> Any:
        """Apply and verify through the REAL connector, then mark the intent succeeded."""

        async def run() -> Any:
            stored = await self.gov.intents.get(CUSTOMER, FINANCE, intent_id)
            assert stored is not None
            request = WriteRequest(
                target=stored.intent.target,
                target_version=stored.intent.target_version,
                proposed_diff=stored.intent.proposed_diff,
            )
            applied = await self.connector.apply(request)
            verified = await self.connector.verify(request)
            done = stored.model_copy(
                update={
                    "intent": stored.intent.model_copy(update={"state": ActionState("succeeded")}),
                    "execution": ExecutionRecord(
                        phase="done",
                        verify_matched=verified.matched,
                        apply_result=applied.model_dump(mode="json"),
                        apply_finished_at=self.gov.now(),
                    ),
                }
            )
            assert stored.etag is not None
            await self.gov.intents.replace(done, if_match=stored.etag)
            return applied

        return self.run(run())

    def scope(self, who: str = STEWARD) -> IdentityScope:
        return self.run(self.gov.scope_of(who))

    @classmethod
    def build(
        cls,
        monkeypatch: pytest.MonkeyPatch,
        *,
        gateway: GatewayRegistration | None = None,
        with_gateway_plane: bool = True,
        publish_policy: bool = True,
    ) -> GatewayWorld:
        parts = compose_governance(monkeypatch)
        composed, clock, audit = parts.composed, parts.clock, parts.audit
        rechecker = parts.rechecker

        def now() -> datetime:
            return datetime.fromtimestamp(clock(), UTC)

        gateways = InMemoryGatewayStore()
        asyncio.run(gateways.create(gateway if gateway is not None else registration()))
        records: Any = InMemoryGatewayRecordStore(ApplyRecord)
        apim = InMemoryApim(service_etag='"svc-1"')
        apim.seed("apis/llm", {"displayName": "LLM", "path": "llm"})
        ref = GatewayRef(gateway_id=GATEWAY_ID, cloud=CloudName.COMMERCIAL, arm_resource_id=RID)
        switch = GatewayModeSwitch(
            gateways,
            customer_id=CUSTOMER,
            domain_id=FINANCE,
            gateway_id=GATEWAY_ID,
            activity=records,
        )
        connector = ApimGatewayConnector(
            ref,
            apim,
            records=records,
            mode=GatewayModeHandler(ref, apim, switch),
            translators=default_translators(records=records, paths=None),
            id_factory=_ids("apply"),
        )
        registry = WriteTargetRegistry()
        registry.register(connector)
        intents = InMemoryIntentStore()
        control = InMemoryExecutionControl()
        actions = ActionService(
            intents,
            auditor=RecordingActionAuditor(),
            rechecker=rechecker,
            execution_control=control,
            clock=now,
            id_factory=_ids("00000000-0000-4000-8000"),
        )
        configure_action_plane(
            composed.app,
            action_service=actions,
            intent_store=intents,
            hitl_service=parts.hitl,
            review_policies=parts.review_policies,
            write_targets=registry,
            permission_rechecker=rechecker,
            execution_control=control,
            audit_repository=audit,
            clock=now,
        )
        if with_gateway_plane:

            def factory(profile: CloudProfile) -> httpx.AsyncClient:
                raise AssertionError("the enforcement API never calls ARM")

            configure_gateway_plane(
                composed.app,
                GatewayPlane(
                    store=gateways, audit=audit, arm_factory=factory, settings=GatewaySettings()
                ),
            )
        composed.app.state.catalog_repository = parts.catalog
        plane = composed.app.state.governance_policy
        assert isinstance(plane, GovernancePolicyPlane)
        gov = GovWorld(
            composed=composed,
            client=composed.client(),
            plane=plane,
            audit_store=parts.audit_store,
            hitl=parts.hitl,
            hitl_store=parts.hitl_store,
            intents=intents,
            rechecker=rechecker,
        )
        world = cls(gov, apim, connector, gateways, records, parts.catalog)
        if publish_policy:
            world.publish_policy()
        return world

    def publish_policy(self) -> None:
        created = self.gov.create(policy_id=POLICY_ID, rules=[allow_rule()])
        assert created.status_code == 201, created.text

        async def run() -> None:
            stored = await self.plane.policies.get(CUSTOMER, POLICY_ID)
            assert stored is not None
            await self.gov.publish_directly(await self.gov.scope_of(STEWARD), stored)

        self.run(run())
