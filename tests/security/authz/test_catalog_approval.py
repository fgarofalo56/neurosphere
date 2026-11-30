"""PRP-108 writer boundary: catalog clients cannot forge executed approval evidence."""

from __future__ import annotations

import json
from pathlib import Path
from uuid import UUID

import pytest
from neurosphere_api.actions.dependencies import get_action_plane
from neurosphere_contracts.catalog.v1.agent_version import AgentVersion
from neurosphere_core.auth.scope import Role
from neurosphere_core.catalog.repo import InMemoryCatalogRepository
from starlette.requests import Request

from ..governance_policy.govpolicy_world import EXPIRES_IN, Extra, install
from .world import Who, World, build_world, run


def test_catalog_update_cannot_forge_agent_approval_without_executed_intent(world: World) -> None:
    dep = world["contoso"]
    maker = Who("contoso", "finance", Role.DOMAIN_STEWARD)
    scope = dep.scope(maker)
    examples = (
        Path(__file__).resolve().parents[3] / "packages/contracts/schemas/catalog/v1/examples/valid"
    )
    raw = json.loads(
        (examples / "agent_version.minimal-and-typical.json").read_text(encoding="utf-8")
    )
    raw.update(
        id="commercial:contoso:foundry:agent_version:synthetic-approval-boundary/v1",
        customer_id="contoso",
        domain_id=maker.domain_id,
        agent_id="commercial:contoso:foundry:agent:synthetic-approval-boundary",
        lifecycle_status="draft",
        approval=None,
    )
    repository = InMemoryCatalogRepository()
    original = run(repository.create_entity(scope, AgentVersion.model_validate(raw)))
    dep.app.state.catalog_repository = repository
    dep.app.state.catalog_clock = dep.clock.dt
    accessible = dep.client.get(
        f"/api/v1/catalog/entities/{original.id}", headers=dep.bearer(maker)
    )
    assert accessible.status_code == 200, accessible.text
    payload = original.model_dump(mode="json")
    payload["tags"] = ["synthetic-writer-control"]
    control = dep.client.put(
        f"/api/v1/catalog/entities/{original.id}",
        json=payload,
        headers={**dep.bearer(maker), "If-Match": original.etag.root},
    )
    assert control.status_code == 200, control.text
    original = AgentVersion.model_validate(control.json())
    payload = original.model_dump(mode="json")
    payload["approval"] = {
        "state": "approved",
        "decided_at": dep.clock.dt().isoformat().replace("+00:00", "Z"),
        "intent_id": str(UUID(int=108)),
        "audit_id": str(UUID(int=109)),
        "reason_code": "synthetic_client_forgery",
    }

    AgentVersion.model_validate(payload)  # The hostile body must satisfy the real contract.
    response = dep.client.put(
        f"/api/v1/catalog/entities/{original.id}",
        json=payload,
        headers={**dep.bearer(maker), "If-Match": original.etag.root},
    )

    # Either reject the forged field or retain the server-owned approval block.
    assert response.status_code in (200, 403, 422), response.text
    stored = run(repository.get_entity(scope, original.id))
    assert isinstance(stored, AgentVersion)
    assert stored.approval is None, (
        "Catalog PUT wrote client-forged approval without any executed intent: " + response.text
    )
    payload["id"] = original.id.replace("/v1", "/v2")
    created = dep.client.post("/api/v1/catalog/entities", json=payload, headers=dep.bearer(maker))
    assert created.status_code == 201, created.text
    assert created.json()["approval"] is None
    # Direct repository writes remain available to the approved executor, not catalog clients.
    executed = stored.model_copy(update={"approval": AgentVersion.model_validate(payload).approval})
    stamped = run(repository.update_entity(scope, executed, stored.etag.root))
    ordinary = stamped.model_dump(mode="json")
    ordinary.pop("approval")
    ordinary["tags"] = ["synthetic-preserve-executed"]
    preserved = dep.client.put(
        f"/api/v1/catalog/entities/{stamped.id}",
        json=ordinary,
        headers={**dep.bearer(maker), "If-Match": stamped.etag.root},
    )
    assert preserved.status_code == 200, preserved.text
    assert preserved.json()["approval"] == stamped.model_dump(mode="json")["approval"]


def seed_approval_version(gd):
    gd.dep.app.state.catalog_repository = gd.catalog
    gd.dep.app.state.catalog_clock = gd.dep.clock.dt
    scope = gd.scope_of(Who(gd.customer, "finance", Role.DOMAIN_STEWARD))
    examples = (
        Path(__file__).resolve().parents[3] / "packages/contracts/schemas/catalog/v1/examples/valid"
    )
    raw = json.loads(
        (examples / "agent_version.minimal-and-typical.json").read_text(encoding="utf-8")
    )
    raw.update(
        id=f"commercial:{gd.customer}:foundry:agent_version:synthetic-abac/v1",
        customer_id=gd.customer,
        domain_id=gd.domain("finance"),
        agent_id=f"commercial:{gd.customer}:foundry:agent:synthetic-abac",
        lifecycle_status="draft",
        approval=None,
    )
    return run(gd.catalog.create_entity(scope, AgentVersion.model_validate(raw)))


@pytest.mark.parametrize("operation", ["submit", "suspend", "status", "pending"])
@pytest.mark.parametrize(
    "dimension", ["no_role", "viewer", "wrong_domain", "wrong_customer", "expired"]
)
def test_approval_route_abac_matrix(operation, dimension):
    gw = install(build_world())
    gd = gw["contoso"]
    entity = seed_approval_version(gd)
    domain = gd.domain("finance")
    maker = Who("contoso", "finance", Role.DOMAIN_STEWARD)
    if dimension == "no_role":
        headers = gd.bearer_extra(Extra.NO_ROLE)
    elif dimension == "expired":
        headers = gd.bearer_extra(Extra.EXPIRED)
        gw.world.clock.advance(EXPIRES_IN + 1)
    elif dimension == "wrong_customer":
        headers = gd.dep.bearer(Who("fabrikam", "finance", Role.DOMAIN_STEWARD))
    elif dimension == "wrong_domain":
        headers = gd.dep.bearer(Who("contoso", "operations", Role.DOMAIN_STEWARD))
    else:
        headers = gd.dep.bearer(Who("contoso", "finance", Role.VIEWER))
    base = f"/api/v1/catalog/approvals/domains/{domain}"
    url = base + ("/pending" if operation == "pending" else f"/agent-versions/{entity.id}")
    body = {"idempotency_key": "synthetic-abac-approval"}
    method = "GET"
    if operation in ("submit", "suspend"):
        method = "POST"
        url += "/" + operation
        if operation == "suspend":
            body["reason_code"] = "policy_violation"
    before = run(gd.catalog.get_entity(gd.scope_of(maker), entity.id))
    response = gd.dep.client.request(
        method, url, headers=headers, json=body if method == "POST" else None
    )
    # Viewer reads are intentionally permitted by data.read; only proposals are denied.
    expected = (
        200
        if dimension == "viewer" and method == "GET"
        else (401 if dimension == "wrong_customer" else 403)
    )
    assert response.status_code == expected, response.text
    assert run(gd.catalog.get_entity(gd.scope_of(maker), entity.id)) == before
    plane = get_action_plane(Request({"type": "http", "app": gd.dep.app, "headers": []}))
    assert not run(plane.intents.list("contoso", domain, limit=100)).items
    if expected == 200:
        assert response.json().get("effect", "neurosphere_state") == "neurosphere_state"


@pytest.mark.parametrize("operation", ["submit", "suspend"])
def test_approval_routes_reject_client_forged_prerequisite_results(operation, world):
    gd = install(world)["contoso"]
    entity = seed_approval_version(gd)
    body = {
        "idempotency_key": "synthetic-forged-prerequisites",
        "prerequisite_results": [{"check_id": "registration_required_owner", "status": "passed"}],
    }
    if operation == "suspend":
        body["reason_code"] = "policy_violation"
    response = gd.dep.client.post(
        f"/api/v1/catalog/approvals/domains/{gd.domain('finance')}/agent-versions/{entity.id}/{operation}",
        json=body,
        headers=gd.dep.bearer(Who("contoso", "finance", Role.DOMAIN_STEWARD)),
    )
    assert response.status_code == 422, response.text
    assert "Extra inputs are not permitted" in response.text


@pytest.mark.parametrize("operation", ["submit", "suspend"])
def test_allowed_approval_route_drafts_only_and_generic_route_cannot_forge_checks(operation, world):
    gd = install(world)["contoso"]
    entity = seed_approval_version(gd)
    headers = gd.dep.bearer(Who("contoso", "finance", Role.DOMAIN_STEWARD))
    body = {"idempotency_key": "synthetic-allowed-approval"}
    if operation == "suspend":
        body["reason_code"] = "policy_violation"
    response = gd.dep.client.post(
        f"/api/v1/catalog/approvals/domains/{gd.domain('finance')}/agent-versions/{entity.id}/{operation}",
        headers=headers,
        json=body,
    )
    assert response.status_code == 201, response.text
    view = response.json()
    assert view["intent"]["action_kind"] == "agent_version_" + (
        "approve" if operation == "submit" else "suspend"
    )
    stored = run(
        gd.catalog.get_entity(
            gd.scope_of(Who("contoso", "finance", Role.DOMAIN_STEWARD)), entity.id
        )
    )
    assert isinstance(stored, AgentVersion)
    assert stored.etag == entity.etag and stored.approval is None
    if operation == "submit":
        checks = view["intent"]["prerequisite_results"]
        assert {c["check_id"] for c in checks} >= {
            "registration_required_owner",
            "registration_required_approval",
        }
    forged = {
        key: view["intent"][key]
        for key in ("action_kind", "target", "target_version", "proposed_diff")
    }
    forged.update(idempotency_key="synthetic-generic-forged-checks", prerequisite_results=[])
    refused = gd.dep.client.post(
        f"/api/v1/actions/domains/{gd.domain('finance')}/intents",
        headers=headers,
        json=forged,
    )
    assert refused.status_code == 422, refused.text
    assert "Extra inputs are not permitted" in refused.text
