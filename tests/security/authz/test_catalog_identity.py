"""ABAC negative suite for the catalog identity routes (PRP-118 item 7).

The suite world serves the real router table, so both routes are mounted at their canonical
``/api/v1/catalog/identity/...`` paths and at the ``/catalog/identity/...`` aliases:

* ``POST /domains/{domain}/run-as`` (``catalog.curate`` on the path domain, rechecked at
  execution; audit ``catalog.identity_declare``)
* ``GET  /domains/{domain}/subjects/{entity_id}`` (``data.read``; audited read
  ``catalog.identity_read``)

=====================================  ====================================================
Dimension                              Expected outcome
=====================================  ====================================================
no role / expired assignment           403 ``permission_missing``, denial recorded, nothing stored
viewer on run-as                       403 ``permission_missing``, nothing stored
steward of another domain              run-as: 403 ``domain_not_curatable`` on the other
                                       domain, 404 ``subject_not_found`` for a subject of it;
                                       read: 404 ``subject_not_found``
wrong customer (other deployment)      run-as 403 ``scope_mismatch`` / read 404, nothing stored
wrong cloud (Government ids)           run-as 403 ``scope_mismatch``, nothing stored
body-supplied scope keys               ignored: the stored documents carry the caller's scope
generic catalog routes                 403 ``identity_route_required`` for workload_identity
=====================================  ====================================================
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from neurosphere_contracts.catalog.v1.workload_identity import WorkloadIdentity
from neurosphere_core.auth.scope import PolicyRoleAssignment, Role
from neurosphere_core.catalog.identity import (
    entitled_to_edge_id,
    entitlement_key,
    runs_as_edge_id,
    workload_identity_id,
)
from neurosphere_core.catalog.repo import InMemoryCatalogRepository
from neurosphere_core.catalog.repo.documents import parse_edge, parse_entity

from .test_agent_match import make_agent, writer_scope
from .test_catalog_access import (
    EXPIRED_OID,
    FIN_ID,
    NO_ROLE_OID,
    NS,
    OPS_ID,
    SCOPE_FIELDS,
    VIEWER_FAB,
    VIEWER_FIN,
    VIEWER_OPS,
    asset,
    audit_count,
    audit_text,
    bearer_for,
)
from .test_catalog_access import _seed_principal as seed_principal  # pyright: ignore[reportPrivateUsage]
from .world import Deployment, Who, World, at, build_world, run

STEWARD_FIN = Who("contoso", "finance", Role.DOMAIN_STEWARD)
STEWARD_OPS = Who("contoso", "operations", Role.DOMAIN_STEWARD)
STEWARD_FAB = Who("fabrikam", "finance", Role.DOMAIN_STEWARD)

CLIENT = "00000000-0000-4000-8000-0000000000a1"
SEEDED_CLIENT = "00000000-0000-4000-8000-0000000000c3"
FIN_AGENT = f"{NS}:foundry:agent:fin-agent"
OPS_AGENT = f"{NS}:foundry:agent:ops-agent"
FIN_GS = f"{NS}:foundry:grounding_source:fin-ledger"
OPS_GS = f"{NS}:foundry:grounding_source:ops-ledger"
SEEDED_IDENTITY = workload_identity_id("commercial", "contoso", client_id=SEEDED_CLIENT)
NEW_IDENTITY = workload_identity_id("commercial", "contoso", client_id=CLIENT)
_EXAMPLES = (
    Path(__file__).resolve().parents[3] / "packages/contracts/schemas/catalog/v1/examples/valid"
)

PREFIXES = {"canonical": "/api/v1/catalog/identity", "alias": "/catalog/identity"}
PREFIX_IDS = list(PREFIXES)


def _example(name: str) -> dict[str, Any]:
    return json.loads((_EXAMPLES / name).read_text(encoding="utf-8"))


def run_as_path(prefix: str, domain: str = FIN_ID) -> str:
    return f"{PREFIXES[prefix]}/domains/{domain}/run-as"


def read_path(prefix: str, entity: str = FIN_AGENT, domain: str = FIN_ID) -> str:
    return f"{PREFIXES[prefix]}/domains/{domain}/subjects/{entity}"


def body(subject: str = FIN_AGENT, **over: Any) -> dict[str, Any]:
    out: dict[str, Any] = {
        "subject_id": subject,
        "identity_kind": "managed_identity_user",
        "client_id": CLIENT,
    }
    out.update(over)
    return out


def _seed_identity_world(repo: InMemoryCatalogRepository) -> None:
    """FIN_AGENT runs as SEEDED_IDENTITY, entitled to one finance and one operations source."""
    scope = writer_scope()
    stamp = "2026-12-01T08:00:00Z"
    ident = _example("workload_identity.managed-identity-user.json")
    ident.update(
        id=SEEDED_IDENTITY,
        customer_id="contoso",
        domain_id=FIN_ID,
        client_id=SEEDED_CLIENT,
        resource_id=None,
        discovery="declared",
        source_connector_id=None,
        display_name="Fin bot identity",
    )
    runs = _example("runs_as.agent-version.json")
    runs.update(
        id=runs_as_edge_id("commercial", "contoso", FIN_AGENT, SEEDED_IDENTITY),
        source_id=FIN_AGENT,
        target_id=SEEDED_IDENTITY,
        customer_id="contoso",
        domain_id=FIN_ID,
        provenance={
            "method": "declared",
            "source_id": "neurosphere-declared",
            "recorded_at": stamp,
        },
    )

    def entitled(target: str, domain: str) -> Any:
        key = entitlement_key("azure_role_assignment", "Storage Blob Data Reader", None)
        return parse_edge(
            {
                **{k: v for k, v in runs.items() if k not in ("relation_type",)},
                "id": entitled_to_edge_id("commercial", "contoso", SEEDED_IDENTITY, target, key),
                "relation_type": "entitled_to",
                "source_id": SEEDED_IDENTITY,
                "target_id": target,
                "domain_id": domain,
                "provenance": {"method": "import", "source_id": "entra-a", "recorded_at": stamp},
                "entitlements": [
                    {
                        "grant_kind": "azure_role_assignment",
                        "role_or_permission": "Storage Blob Data Reader",
                        "role_definition_ref": None,
                        "scope_ref": None,
                        "plane": "data",
                        "access": "read",
                        "source": "arm",
                        "first_observed": stamp,
                        "last_observed": stamp,
                        "valid_to": None,
                        "access_reason": None,
                    }
                ],
            }
        )

    async def seed() -> None:
        await repo.create_entity(scope, parse_entity(ident))
        await repo.put_edge(scope, parse_edge(runs), None)
        await repo.put_edge(scope, entitled(FIN_GS, FIN_ID), None)
        await repo.put_edge(scope, entitled(OPS_GS, OPS_ID), None)

    run(seed())


def install(world: World) -> InMemoryCatalogRepository:
    repo = InMemoryCatalogRepository()
    scope = writer_scope()

    async def seed() -> None:
        for entity in (
            make_agent("fin-agent", "finance", tags=["t"], description="fin agent"),
            make_agent("ops-agent", "operations", tags=["t"], description="ops agent"),
            asset("fin-ledger", FIN_ID),
            asset("ops-ledger", OPS_ID),
        ):
            await repo.create_entity(scope, entity)

    run(seed())
    _seed_identity_world(repo)
    for dep in world.deployments.values():
        dep.app.state.catalog_repository = repo
        dep.app.state.catalog_clock = dep.clock.dt
        dep.app.state.audit_repository = dep.audit_repo
    seed_principal(world["contoso"], NO_ROLE_OID, roles=())
    expiring = PolicyRoleAssignment(
        assignment_id="ra-expiring",
        role=Role.DOMAIN_STEWARD,
        domain_ids=(FIN_ID,),
        expires_at=at(10),
    )
    seed_principal(world["contoso"], EXPIRED_OID, roles=(expiring,))
    return repo


@pytest.fixture(scope="module")
def shared() -> tuple[World, InMemoryCatalogRepository]:
    world = build_world()
    return world, install(world)


@pytest.fixture
def fresh(world: World) -> tuple[World, InMemoryCatalogRepository]:
    return world, install(world)


def stored_identity(repo: InMemoryCatalogRepository, identity_id: str = NEW_IDENTITY) -> Any:
    return run(repo.get_entity(writer_scope(), identity_id))


def post(dep: Deployment, path: str, headers: dict[str, str], payload: Any) -> Any:
    return dep.client.post(path, headers=headers, json=payload)


def test_every_identity_route_has_a_case() -> None:
    from fastapi.routing import APIRoute
    from neurosphere_api.catalog.identity import build_router

    served = {
        (r.path, m)
        for r in build_router().routes
        if isinstance(r, APIRoute)
        for m in sorted(r.methods or ())
    }
    assert served == {
        ("/domains/{domain}/run-as", "POST"),
        ("/domains/{domain}/subjects/{entity_id}", "GET"),
    }


@pytest.mark.parametrize("prefix", PREFIX_IDS)
@pytest.mark.parametrize("who", ["no-role", "expired"])
def test_no_role_and_expired_are_denied_on_both_routes(
    fresh: tuple[World, InMemoryCatalogRepository], prefix: str, who: str
) -> None:
    world, repo = fresh
    dep = world["contoso"]
    if who == "expired":
        world.clock.advance(11)
    headers = bearer_for(dep, NO_ROLE_OID if who == "no-role" else EXPIRED_OID)
    for response in (
        post(dep, run_as_path(prefix), headers, body()),
        dep.client.get(read_path(prefix), headers=headers),
    ):
        assert response.status_code == 403, response.text
        assert response.json()["reason"] == "permission_missing"
        assert "Fin bot identity" not in response.text
    assert stored_identity(repo) is None


@pytest.mark.parametrize("prefix", PREFIX_IDS)
def test_viewer_cannot_declare(
    shared: tuple[World, InMemoryCatalogRepository], prefix: str
) -> None:
    world, repo = shared
    dep = world["contoso"]
    before = audit_count(dep)
    response = post(dep, run_as_path(prefix), dep.bearer(VIEWER_FIN), body())
    assert response.status_code == 403, response.text
    assert response.json()["reason"] == "permission_missing"
    assert audit_count(dep) == before + 1
    assert stored_identity(repo) is None


@pytest.mark.parametrize("prefix", PREFIX_IDS)
def test_steward_of_another_domain(
    shared: tuple[World, InMemoryCatalogRepository], prefix: str
) -> None:
    world, repo = shared
    dep = world["contoso"]
    ops = dep.bearer(STEWARD_OPS)
    on_fin = post(dep, run_as_path(prefix, FIN_ID), ops, body())
    assert on_fin.status_code == 403 and on_fin.json()["reason"] == "domain_not_curatable"
    fin_subject = post(dep, run_as_path(prefix, OPS_ID), ops, body(FIN_AGENT))
    assert fin_subject.status_code == 404 and fin_subject.json()["reason"] == "subject_not_found"
    read = dep.client.get(read_path(prefix), headers=dep.bearer(VIEWER_OPS))
    assert read.status_code == 404 and read.json()["reason"] == "subject_not_found"
    assert "Fin bot identity" not in read.text
    assert stored_identity(repo) is None


@pytest.mark.parametrize("prefix", PREFIX_IDS)
def test_wrong_customer(shared: tuple[World, InMemoryCatalogRepository], prefix: str) -> None:
    world, repo = shared
    fab = world["fabrikam"]
    fab_fin = "commercial:fabrikam:catalog:domain:finance"
    declared = post(fab, run_as_path(prefix, fab_fin), fab.bearer(STEWARD_FAB), body())
    assert declared.status_code == 403 and declared.json()["reason"] == "scope_mismatch"
    read = fab.client.get(read_path(prefix, FIN_AGENT, fab_fin), headers=fab.bearer(VIEWER_FAB))
    assert read.status_code == 404
    assert "Fin bot identity" not in read.text
    assert stored_identity(repo) is None


@pytest.mark.parametrize("prefix", PREFIX_IDS)
def test_wrong_cloud(shared: tuple[World, InMemoryCatalogRepository], prefix: str) -> None:
    world, repo = shared
    dep = world["contoso"]
    gov_agent = "government:contoso:foundry:agent:gov-agent"
    response = post(dep, run_as_path(prefix), dep.bearer(STEWARD_FIN), body(gov_agent))
    assert response.status_code == 403 and response.json()["reason"] == "scope_mismatch"
    assert stored_identity(repo) is None


@pytest.mark.parametrize("prefix", PREFIX_IDS)
def test_read_hides_out_of_scope_targets_and_audits_counts_only(
    shared: tuple[World, InMemoryCatalogRepository], prefix: str
) -> None:
    world, _repo = shared
    dep = world["contoso"]
    before = audit_count(dep)
    response = dep.client.get(read_path(prefix), headers=dep.bearer(VIEWER_FIN))
    assert response.status_code == 200, response.text
    (identity,) = response.json()["identities"]
    assert [e["target_id"] for e in identity["entitlements"]] == [FIN_GS]
    assert OPS_GS not in response.text and "ops-ledger" not in response.text
    assert audit_count(dep) == before + 1
    tail = audit_text(dep)
    assert "catalog.identity_read" in tail
    assert SEEDED_CLIENT not in tail and "Fin bot identity" not in tail


@pytest.mark.parametrize("prefix", PREFIX_IDS)
@pytest.mark.parametrize("field,value", SCOPE_FIELDS, ids=[f for f, _ in SCOPE_FIELDS])
def test_body_supplied_scope_is_ignored(
    fresh: tuple[World, InMemoryCatalogRepository], prefix: str, field: str, value: Any
) -> None:
    world, repo = fresh
    dep = world["contoso"]
    response = post(dep, run_as_path(prefix), dep.bearer(STEWARD_FIN), body(**{field: value}))
    assert response.status_code == 201, response.text
    stored = stored_identity(repo)
    assert stored is not None
    assert (stored.cloud.root, stored.customer_id.root, stored.domain_id.root) == (
        "commercial",
        "contoso",
        FIN_ID,
    )


def test_steward_is_served_so_the_refusals_are_real(
    fresh: tuple[World, InMemoryCatalogRepository],
) -> None:
    world, repo = fresh
    dep = world["contoso"]
    response = post(dep, run_as_path("canonical"), dep.bearer(STEWARD_FIN), body())
    assert response.status_code == 201, response.text
    assert stored_identity(repo) is not None
    assert "catalog.identity_declare" in audit_text(dep)


@pytest.mark.parametrize(
    ("method", "path", "payload"),
    [
        ("POST", "/api/v1/catalog/entities", "doc"),
        ("POST", "/api/v1/catalog/import", "import"),
        ("PUT", f"/api/v1/catalog/entities/{SEEDED_IDENTITY}", "doc"),
    ],
    ids=["create", "import", "update"],
)
def test_generic_catalog_routes_cannot_write_a_workload_identity(
    fresh: tuple[World, InMemoryCatalogRepository], method: str, path: str, payload: str
) -> None:
    world, repo = fresh
    dep = world["contoso"]
    doc = _example("workload_identity.managed-identity-user.json")
    doc.update(id=NEW_IDENTITY, domain_id=FIN_ID, client_id=CLIENT, resource_id=None)
    if method == "PUT":
        doc.update(id=SEEDED_IDENTITY, client_id=CLIENT, discovery="discovered")
    sent = {"items": [doc], "dry_run": False} if payload == "import" else doc
    headers = {**dep.bearer(STEWARD_FIN), "If-Match": "*"}
    if method == "PUT":
        current = run(repo.get_entity(writer_scope(), SEEDED_IDENTITY))
        assert current is not None
        headers["If-Match"] = current.etag.root
    response = dep.client.request(method, path, headers=headers, json=sent)
    assert response.status_code in (403, 422), response.text
    assert "identity_route_required" in response.text
    assert stored_identity(repo) is None
    seeded = run(repo.get_entity(writer_scope(), SEEDED_IDENTITY))
    assert isinstance(seeded, WorkloadIdentity) and seeded.client_id is not None
    assert str(seeded.client_id.root) == SEEDED_CLIENT
    assert str(seeded.discovery) == "declared"
