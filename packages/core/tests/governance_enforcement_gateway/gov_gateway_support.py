"""Fixtures for the PRP-112 core compiler tests: a published policy and a gateway binding."""

from __future__ import annotations

from typing import Any

from neurosphere_contracts.policy.v1.enforcement_binding import EnforcementBinding
from neurosphere_contracts.policy.v1.policy_definition import PolicyDefinition
from neurosphere_core.governance.enforcement.gateway import OwnedProduct
from neurosphere_core.governance.policy import binding_id_for

CUSTOMER = "acme"
DOMAIN = "commercial:acme:neurosphere:domain:support"
GATEWAY_ID = "gw-" + "a" * 32
GATEWAY_TARGET = f"commercial:{CUSTOMER}:apim:apim_gateway:{GATEWAY_ID}"
POLICY_ID = "support-governance"
BINDING_ID = binding_id_for(CUSTOMER, POLICY_ID, "gateway", GATEWAY_TARGET)
DEPLOY_A = f"commercial:{CUSTOMER}:foundry:model_deployment:eastus2/chat-prod"
DEPLOY_B = f"commercial:{CUSTOMER}:foundry:model_deployment:gpt-4o-prod"
GRANT_1 = f"commercial:{CUSTOMER}:neurosphere:grant:support/analyst-gpt-4o"
GRANT_2 = f"commercial:{CUSTOMER}:neurosphere:grant:support/bot-gpt-4o"


def allow_rule(
    deployments: list[str] | None = None,
    models: list[dict[str, Any]] | None = None,
    rule_id: str = "model-allow",
) -> dict[str, Any]:
    return {
        "rule_id": rule_id,
        "kind": "model_allow_list",
        "severity": None,
        "applies_to": {"entity_types": [], "tags": [], "environments": [], "entity_ids": []},
        "params": {
            "allowed_models": models if models is not None else [{"model_name": "gpt-4o"}],
            "allowed_deployment_ids": deployments if deployments is not None else [DEPLOY_A],
        },
    }


def policy(
    rules: list[dict[str, Any]] | None = None,
    *,
    status: str = "published",
    cloud: str = "commercial",
    domain: str = DOMAIN,
) -> PolicyDefinition:
    published = status == "published"
    return PolicyDefinition.model_validate(
        {
            "schema_version": "1.2.0",
            "policy_id": POLICY_ID,
            "policy_version": 2,
            "previous_version": 1,
            "cloud": cloud,
            "customer_id": CUSTOMER,
            "domain_id": domain,
            "display_name": "Support governance",
            "document_url": None,
            "status": status,
            "mode": "audit",
            "severity": "medium",
            "rules": rules if rules is not None else [allow_rule()],
            "content_sha256": "sha256:" + "ab" * 32,
            "created_by": f"{cloud}:{CUSTOMER}:entra:person:p-" + "1" * 64,
            "created_at": "2026-11-01T10:00:00Z",
            "published_at": "2026-11-02T10:00:00Z" if published else None,
            "published_intent_id": "00000001-0000-4000-8000-000000000001" if published else None,
            "published_audit_id": "00000002-0000-4000-8000-000000000002" if published else None,
        }
    )


def binding(
    *,
    mode: str = "enforce",
    point: str = "gateway",
    target: str | None = GATEWAY_TARGET,
    cloud: str = "commercial",
    state: str = "pending",
) -> EnforcementBinding:
    return EnforcementBinding.model_validate(
        {
            "schema_version": "1.2.0",
            "binding_id": BINDING_ID,
            "cloud": cloud,
            "customer_id": CUSTOMER,
            "domain_id": DOMAIN,
            "policy_id": POLICY_ID,
            "point": point,
            "target": None
            if target is None
            else {"canonical_id": target, "entity_type": "apim_gateway"},
            "mode": mode,
            "state": state,
        }
    )


def owned(*grants: str) -> list[OwnedProduct]:
    return [
        OwnedProduct(grant_id=g, apply_record=f"apply-{i:04d}") for i, g in enumerate(grants, 1)
    ]
