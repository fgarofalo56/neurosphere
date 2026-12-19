"""ABAC negative suite for ``POST /catalog/access/could`` (PRP-119 item 4).

Reuses the PRP-73 access world and adds, per domain, a run-as identity that is entitled to the
domain's data asset. Per dimension (canonical path and alias):

=====================================  ====================================================
no role                                403, denial recorded, nothing read
viewer assigned to another domain      200 with nothing of the unreadable domain, no denial
wrong customer (other deployment)      200 with nothing, no denial
wrong cloud (Government ids)           200 with nothing
expired assignment                     403, denial recorded
body-supplied customer/cloud/scope     422, never honoured; 403 first for a caller with no role
=====================================  ====================================================
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from neurosphere_core.catalog.repo.documents import parse_edge, parse_entity

from .test_agent_match import writer_scope
from .test_catalog_access import (
    EXPIRED_OID,
    FIN_AGENT_W,
    FIN_ASSET,
    FIN_ID,
    HR_ID,
    NO_ROLE_OID,
    NS,
    OPS_AGENT,
    OPS_ASSET,
    OPS_ID,
    VIEWER_FAB,
    VIEWER_FIN,
    VIEWER_OPS,
    AccessWorld,
    assert_nothing_from,
    audit_count,
    bearer_for,
    example,
)
from .test_catalog_access import aworld as aworld
from .world import run

CANONICAL = "/api/v1/catalog/access/could"
ALIAS = "/catalog/access/could"
PATHS = [pytest.param(CANONICAL, id="canonical"), pytest.param(ALIAS, id="alias")]
BODY: dict[str, Any] = {"sensitivity_categories": ["pii"], "min_access": "read"}
FIN_IDENTITY = f"{NS}:entra:workload_identity:fin-mi"
OPS_IDENTITY = f"{NS}:entra:workload_identity:ops-mi"
STAMP = "2026-12-01T08:00:00Z"


def _identity(name: str, domain: str) -> Any:
    raw = example("workload_identity.managed-identity-user.json")
    raw.update(
        id=f"{NS}:entra:workload_identity:{name}",
        domain_id=domain,
        customer_id="contoso",
        client_id=None,
        resource_id=None,
        discovery="discovered",
        display_name=f"Identity {name}",
        version=1,
        etag="e",
        attributes={
            "entitlement_collection": "collected",
            "entitlement_collected_at": "2026-12-18T08:00:00Z",
            "entitlement_planes": "azure_rbac",
        },
    )
    return parse_entity(raw)


def _edge(name: str, source: str, target: str, domain: str, template: str) -> Any:
    raw = example(template)
    raw.update(
        id=f"{NS}:neurosphere:{name}",
        source_id=source,
        target_id=target,
        domain_id=domain,
        customer_id="contoso",
        version=1,
        etag="e",
        first_observed=STAMP,
        last_observed=STAMP,
    )
    return parse_edge(raw)


@pytest.fixture
def cworld(aworld: AccessWorld) -> AccessWorld:
    repo = aworld.repo

    async def seed() -> None:
        scope = writer_scope()
        await repo.create_entity(scope, _identity("fin-mi", FIN_ID))
        await repo.create_entity(scope, _identity("ops-mi", OPS_ID))
        for name, subject, identity, asset, domain in (
            ("fin", FIN_AGENT_W, FIN_IDENTITY, FIN_ASSET, FIN_ID),
            ("ops", OPS_AGENT, OPS_IDENTITY, OPS_ASSET, OPS_ID),
        ):
            await repo.put_edge(
                scope,
                _edge(f"runs_as:{name}", subject, identity, domain, "runs_as.agent-version.json"),
                None,
            )
            await repo.put_edge(
                scope,
                _edge(
                    f"entitled_to:{name}",
                    identity,
                    asset,
                    domain,
                    "entitled_to.two-entitlements.json",
                ),
                None,
            )

    run(seed())
    return aworld


def _post(dep: Any, path: str, headers: dict[str, str], body: dict[str, Any] | None = None) -> Any:
    return dep.client.post(path, headers=headers, json=BODY if body is None else body)


@pytest.mark.parametrize("path", PATHS)
def test_in_scope_control_is_served(cworld: AccessWorld, path: str) -> None:
    dep = cworld.world["contoso"]
    response = _post(dep, path, dep.bearer(VIEWER_FIN))
    assert response.status_code == 200, response.text
    subjects = {r["subject_id"] for r in response.json()["rows"]}
    assert subjects == {FIN_AGENT_W}


@pytest.mark.parametrize("path", PATHS)
def test_no_role(cworld: AccessWorld, path: str) -> None:
    dep = cworld.world["contoso"]
    attempts, audited = len(dep.recorder.attempts), audit_count(dep)
    response = _post(dep, path, bearer_for(dep, NO_ROLE_OID))
    assert response.status_code == 403, response.text
    assert response.json()["reason"] == "permission_missing"
    assert len(dep.recorder.attempts) == attempts + 1
    assert audit_count(dep) == audited + 1
    for fragment in ("fin-mi", "ops-mi", "Asset customers"):
        assert fragment not in response.text


@pytest.mark.parametrize("path", PATHS)
def test_no_token_is_unauthorized(cworld: AccessWorld, path: str) -> None:
    dep = cworld.world["contoso"]
    assert _post(dep, path, {}).status_code == 401


@pytest.mark.parametrize("path", PATHS)
def test_viewer_of_another_domain_sees_nothing_of_finance(cworld: AccessWorld, path: str) -> None:
    dep = cworld.world["contoso"]
    attempts = len(dep.recorder.attempts)
    response = _post(dep, path, dep.bearer(VIEWER_OPS))
    assert response.status_code == 200, response.text
    assert len(dep.recorder.attempts) == attempts
    payload = response.json()
    assert {r["subject_id"] for r in payload["rows"]} == {OPS_AGENT}
    assert_nothing_from(payload, FIN_ASSET, FIN_ID, FIN_IDENTITY, FIN_AGENT_W)
    named = _post(dep, path, dep.bearer(VIEWER_OPS), {**BODY, "domain_ids": [FIN_ID]})
    assert named.status_code == 200
    assert named.json()["rows"] == [] and named.json()["assets"] == []
    assert_nothing_from(named.json(), FIN_ASSET, FIN_IDENTITY)


@pytest.mark.parametrize("path", PATHS)
def test_wrong_customer(cworld: AccessWorld, path: str) -> None:
    fab = cworld.world["fabrikam"]
    response = _post(fab, path, fab.bearer(VIEWER_FAB))
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["rows"] == []
    assert_nothing_from(payload, "contoso", FIN_ASSET, OPS_ASSET, FIN_IDENTITY, OPS_IDENTITY)


@pytest.mark.parametrize("path", PATHS)
def test_wrong_cloud(cworld: AccessWorld, path: str) -> None:
    dep = cworld.world["contoso"]
    gov = "government:contoso:foundry:grounding_source:gov-ledger"
    body = {**BODY, "asset_ids": [gov], "domain_ids": ["government:contoso:catalog:domain:finance"]}
    response = _post(dep, path, dep.bearer(VIEWER_FIN), body)
    assert response.status_code == 200, response.text
    assert response.json()["rows"] == []
    assert_nothing_from(response.json(), "government")


@pytest.mark.parametrize("path", PATHS)
def test_expired_assignment(cworld: AccessWorld, path: str) -> None:
    dep = cworld.world["contoso"]
    cworld.world.clock.advance(11)
    attempts = len(dep.recorder.attempts)
    response = _post(dep, path, bearer_for(dep, EXPIRED_OID))
    assert response.status_code == 403, response.text
    assert len(dep.recorder.attempts) == attempts + 1


SCOPE_FIELDS: tuple[tuple[str, Any], ...] = (
    ("customer_id", "fabrikam"),
    ("tenant_id", "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d"),
    ("cloud", "government"),
    ("domain_id", OPS_ID),
    ("allowed_domains", [OPS_ID]),
    ("scope", {"customer_id": "fabrikam", "cloud": "government"}),
)


@pytest.mark.parametrize("path", PATHS)
@pytest.mark.parametrize(("field", "value"), SCOPE_FIELDS, ids=[f for f, _ in SCOPE_FIELDS])
def test_body_supplied_scope_is_refused(
    cworld: AccessWorld, path: str, field: str, value: Any
) -> None:
    dep = cworld.world["contoso"]
    audited = audit_count(dep)
    response = _post(dep, path, dep.bearer(VIEWER_FIN), {**BODY, field: value})
    assert response.status_code == 422, response.text
    assert audit_count(dep) == audited
    assert "fin-mi" not in response.text


@pytest.mark.parametrize("path", PATHS)
def test_scope_fields_do_not_reach_a_caller_without_a_role(cworld: AccessWorld, path: str) -> None:
    dep = cworld.world["contoso"]
    body = {**BODY, "customer_id": "fabrikam", "domain_id": FIN_ID, "x": HR_ID}
    assert _post(dep, path, bearer_for(dep, NO_ROLE_OID), body).status_code == 403


def test_the_route_inventory_has_one_could_route() -> None:
    from fastapi.routing import APIRoute
    from neurosphere_api.catalog.access.could import build_router

    served = {
        (r.path, m)
        for r in build_router().routes
        if isinstance(r, APIRoute)
        for m in sorted(r.methods or ())
    }
    assert served == {("", "POST")}
    assert isinstance(json.dumps(sorted(served)), str)
