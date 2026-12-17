"""Fixtures for the PRP-112 governance enforcement tests (all against ``InMemoryApim``).

A connector with the production translators, grant publications made through the connector itself
(so the apply records that prove ownership are real), and gateway enforcement plans.
"""

from __future__ import annotations

import hashlib
from typing import Any, Literal

from apim_write_support import (  # pyright: ignore[reportMissingImports]
    GATEWAY,
    GATEWAY_ID,
    SERVICE_ETAG,
    mode_handler,
)
from neurosphere_connector.write import WriteRequest
from neurosphere_connector_apim_gateway import (
    ApimGatewayConnector,
    InMemoryApim,
    InMemoryApplyRecordStore,
    default_translators,
)
from neurosphere_connector_apim_gateway.enforcement import (
    VERSION_GOV_ABSENT,
    VERSION_GOV_PRESENT,
)
from neurosphere_connector_apim_gateway.grants import (
    APPLY_RECORD_PATH,
    PUBLICATION_PATH,
    RESOURCES_PATH,
    VERSION_PUBLISHED,
    VERSION_UNPUBLISHED,
    publication_names,
)
from neurosphere_connector_apim_gateway.mcp import InMemoryApiPathIndex
from neurosphere_contracts.actions.v1.action_intent import PatchOperation, ProposedDiff
from neurosphere_contracts.actions.v1.target_ref import TargetRef
from neurosphere_core.governance.enforcement.gateway import (
    GatewayEnforcementPlan,
    OwnedProduct,
    apply_diff,
)

CUSTOMER = "cust1"
GRANT_1 = f"commercial:{CUSTOMER}:neurosphere:grant:g1"
GRANT_2 = f"commercial:{CUSTOMER}:neurosphere:grant:g2"
OID = "11111111-2222-4333-8444-555555555555"
BINDING_ID = "b-" + hashlib.sha256(b"binding").hexdigest()[:32]
BINDING_TARGET = f"commercial:{CUSTOMER}:neurosphere:enforcement_binding:{BINDING_ID}"
KIND = "gateway_policy_apply"

__all__ = [
    "BINDING_ID",
    "BINDING_TARGET",
    "GATEWAY_ID",
    "GRANT_1",
    "GRANT_2",
    "KIND",
    "VERSION_GOV_ABSENT",
    "VERSION_GOV_PRESENT",
    "gov_plan",
    "gov_request",
    "grant_request",
    "make_world",
    "publish",
    "reviewed",
    "unpublish",
]


def make_world(
    *, records: InMemoryApplyRecordStore | None = None, with_records: bool = True
) -> tuple[ApimGatewayConnector, InMemoryApim, InMemoryApplyRecordStore]:
    apim = InMemoryApim(service_etag=SERVICE_ETAG)
    apim.seed("apis/llm", {"displayName": "LLM", "path": "llm"})
    store = records if records is not None else InMemoryApplyRecordStore()
    counter = iter(range(1, 1000))
    conn = ApimGatewayConnector(
        GATEWAY,
        apim,
        records=store,
        mode=mode_handler(apim),
        translators=default_translators(
            records=store if with_records else None, paths=InMemoryApiPathIndex(apim)
        ),
        id_factory=lambda: f"apply-{next(counter)}",
    )
    return conn, apim, store


def grant_request(*ops: PatchOperation, version: str, grant: str = GRANT_1) -> WriteRequest:
    return WriteRequest(
        target=TargetRef(canonical_id=grant, entity_type="grant"),
        target_version=version,
        proposed_diff=ProposedDiff(format="json_patch", operations=list(ops)),
    )


def publish_ops(access: Literal["subscription", "entra"] = "subscription") -> list[PatchOperation]:
    value: dict[str, Any] = {
        "gateway_id": GATEWAY_ID,
        "api_id": "llm",
        "access": access,
        "principal_kind": "application",
        "principal_object_id": OID,
        "tokens_per_minute": 5000,
    }
    return [PatchOperation(op="add", path=PUBLICATION_PATH, value=value)]


async def reviewed(conn: ApimGatewayConnector, req: WriteRequest) -> WriteRequest:
    result = await conn.dry_run(req)
    return req.model_copy(update={"proposed_diff": result.planned_diff})


async def publish(
    conn: ApimGatewayConnector,
    grant: str = GRANT_1,
    access: Literal["subscription", "entra"] = "subscription",
) -> str:
    """Publish ``grant`` through the connector; returns the publish apply record id."""
    req = grant_request(*publish_ops(access), version=VERSION_UNPUBLISHED, grant=grant)
    result = await conn.apply(await reviewed(conn, req))
    assert result.rollback_token is not None
    return result.rollback_token


async def unpublish(conn: ApimGatewayConnector, record: str, grant: str = GRANT_1) -> None:
    names = publication_names(grant)
    created = [names.subscription, names.link("llm"), names.product_policy, names.product]
    ops = [
        PatchOperation(op="test", path="/publication/gateway_id", value=GATEWAY_ID),
        PatchOperation(op="test", path=APPLY_RECORD_PATH, value=record),
        PatchOperation(op="test", path=RESOURCES_PATH, value=created),
        PatchOperation(op="remove", path=PUBLICATION_PATH),
    ]
    req = grant_request(*ops, version=VERSION_PUBLISHED, grant=grant)
    await conn.apply(await reviewed(conn, req))


def gov_plan(
    products: list[tuple[str, str]],
    *,
    stage: Literal["apply", "remove"] = "apply",
    rollout: Literal["canary", "all"] = "canary",
    records: tuple[str, ...] = (),
    deployments: tuple[str, ...] = ("chat-prod",),
    gateway_id: str = GATEWAY_ID,
) -> GatewayEnforcementPlan:
    return GatewayEnforcementPlan(
        binding_id=BINDING_ID,
        binding_target=BINDING_TARGET,
        policy_id="support-governance",
        policy_version=2,
        gateway_id=gateway_id,
        stage=stage,
        rollout=rollout,
        products=tuple(OwnedProduct(grant_id=g, apply_record=r) for g, r in sorted(products)),
        allowed_deployment_ids=tuple(
            f"commercial:{CUSTOMER}:foundry:model_deployment:{d}" for d in deployments
        ),
        allowed_deployments=tuple(sorted(deployments)),
        records=records,
    )


def gov_request(plan: GatewayEnforcementPlan, *, version: str = VERSION_GOV_ABSENT) -> WriteRequest:
    return WriteRequest(
        target=TargetRef(canonical_id=plan.binding_target, entity_type="enforcement_binding"),
        target_version=version,
        proposed_diff=apply_diff(plan),
    )
