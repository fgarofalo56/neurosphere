"""Synthetic builders for the identity model tests (no real tenant ids anywhere)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from neurosphere_contracts.scope.v1.identity_scope import IdentityScope as ContractScope
from neurosphere_core.catalog.identity import runs_as_edge_id, workload_identity_id
from neurosphere_core.catalog.repo.documents import parse_edge, parse_entity
from neurosphere_core.scope import IdentityScope

VALID = Path(__file__).resolve().parents[3] / "contracts/schemas/catalog/v1/examples/valid"
NS = "acme"
D1 = f"commercial:{NS}:neurosphere:domain:d1"
D2 = f"commercial:{NS}:neurosphere:domain:d2"
#: Obviously synthetic client ids (contract-shaped, zero entropy).
CLIENT_A = "00000000-0000-4000-8000-0000000000a1"
CLIENT_B = "00000000-0000-4000-8000-0000000000b2"
RG = "/subscriptions/sub-synthetic-1/resourceGroups/rg-demo"
T = "2026-12-01T08:00:00Z"


def make_scope(domains: list[str], role: str = "domain_steward") -> IdentityScope:
    payload: dict[str, Any] = {
        "schema_version": "1.0.0",
        "cloud": "commercial",
        "customer_id": NS,
        "principal": {
            "principal_id": f"commercial:{NS}:idp:person:p1",
            "principal_pseudonym": "p-0001",
            "principal_kind": "user",
        },
        "roles": [{"role": role, "domain_ids": domains}],
        "allowed_domains": domains,
        "allowed_resources": [],
        "policy_version": "v1",
        "derived_at": "2026-01-01T00:00:00Z",
        "scope_hash": "sha256:" + hashlib.sha256(b"x").hexdigest(),
    }
    return IdentityScope._from_verified_contract(ContractScope.model_validate(payload))


def _example(name: str) -> dict[str, Any]:
    return json.loads((VALID / name).read_text(encoding="utf-8"))


def agent_version(name: str = "bot", domain: str = D1, state: str | None = None) -> Any:
    raw = _example("agent_version.minimal-and-typical.json")
    raw.update(
        id=f"commercial:{NS}:foundry:agent_version:{name}/v1",
        agent_id=f"commercial:{NS}:foundry:agent:{name}",
        customer_id=NS,
        domain_id=domain,
        version=1,
        etag="e",
        approval=None if state is None else {"state": state},
    )
    return parse_entity(raw)


def grounding(
    name: str = "idx", domain: str = D1, resource_ref: str | None = None, **over: Any
) -> Any:
    raw = _example("grounding_source.external-labels.json")
    raw.update(
        id=f"commercial:{NS}:foundry:grounding_source:{name}",
        customer_id=NS,
        domain_id=domain,
        version=1,
        etag="e",
        resource_ref=resource_ref,
    )
    raw.update(over)
    return parse_entity(raw)


def identity(client_id: str = CLIENT_A, domain: str = D1, **over: Any) -> Any:
    raw = _example("workload_identity.managed-identity-user.json")
    raw.update(
        id=workload_identity_id("commercial", NS, client_id=client_id),
        customer_id=NS,
        domain_id=domain,
        client_id=client_id,
        resource_id=None,
        discovery="declared",
        source_connector_id=None,
        version=1,
        etag="e",
    )
    raw.update(over)
    return parse_entity(raw)


def _slug(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:24]


def edge(kind: str, source_id: str, target_id: str, domain: str = D1, **over: Any) -> Any:
    runs = kind == "runs_as"
    name = "runs_as.agent-version.json" if runs else "entitled_to.two-entitlements.json"
    raw = _example(name)
    edge_id = (
        runs_as_edge_id("commercial", NS, source_id, target_id)
        if kind == "runs_as"
        else f"commercial:{NS}:entra:entitled_to:{_slug(target_id)}"
    )
    raw.update(
        id=edge_id,
        source_id=source_id,
        target_id=target_id,
        customer_id=NS,
        domain_id=domain,
        version=1,
        etag="e",
        first_observed=T,
        last_observed=T,
        created_at=T,
        updated_at=T,
    )
    raw.update(over)
    return parse_edge(raw)


def agent(name: str = "bot", domain: str = D1) -> Any:
    raw = _example("agent.minimal-and-typical.json")
    raw.update(
        id=f"commercial:{NS}:foundry:agent:{name}",
        current_version_id=f"commercial:{NS}:foundry:agent_version:{name}/v1",
        customer_id=NS,
        domain_id=domain,
        version=1,
        etag="e",
    )
    return parse_entity(raw)


def usage_edge(
    relation: str, agent_name: str, asset_id: str, last_observed: str, domain: str = D1
) -> Any:
    """A reads or writes edge from an agent to an asset."""
    raw = _example(f"{relation}.inferred.json")
    raw.update(
        id=f"commercial:{NS}:neurosphere:{relation}:{_slug(agent_name + asset_id)}",
        source_id=f"commercial:{NS}:foundry:agent:{agent_name}",
        target_id=asset_id,
        customer_id=NS,
        domain_id=domain,
        version=1,
        etag="e",
        last_observed=last_observed,
    )
    return parse_edge(raw)


def policy(params: dict[str, Any]) -> Any:
    """A policy definition with one identity_entitlement rule."""
    from neurosphere_contracts.policy.v1.policy_definition import PolicyDefinition

    folder = VALID.parents[3] / "policy" / "v1" / "examples" / "valid"
    raw = json.loads((folder / "policy-definition.all-kinds.json").read_text(encoding="utf-8"))
    raw["rules"] = [
        {
            "rule_id": "rule-1",
            "kind": "identity_entitlement",
            "severity": None,
            "applies_to": {"entity_types": [], "tags": [], "environments": [], "entity_ids": []},
            "params": params,
        }
    ]
    return PolicyDefinition.model_validate(raw)
