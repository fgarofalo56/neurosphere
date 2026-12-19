"""ABAC negative suite for the customer label routes (PRP-120 item 5).

The suite world serves the real router table, so every route is mounted at its canonical
``/api/v1/catalog/labels/...`` path and at the ``/catalog/labels/...`` alias:

* ``GET /domains/{domain}/status``, ``/mappings``, ``/unmapped``: ``data.read`` on the path domain
* ``PUT /domains/{domain}/mappings/{id}``: ``catalog.curate`` on the path domain, ``If-Match``

=====================================  ====================================================
Dimension                              Expected outcome
=====================================  ====================================================
no role / expired assignment           403 ``permission_missing``, nothing stored or shown
viewer on the write                    403 ``permission_missing``, nothing stored
steward of another domain              write: 403 ``domain_not_curatable``; reads: nothing
wrong customer (other deployment)      the other customer's labels and mappings never appear
body-supplied scope keys               ignored: the stored mapping carries the caller's scope
=====================================  ====================================================
"""

from __future__ import annotations

from typing import Any

import pytest
from neurosphere_core.admin.store import InMemoryAdminConfigRepository
from neurosphere_core.catalog.repo import InMemoryCatalogRepository

from .test_agent_match import writer_scope
from .test_catalog_access import (
    EXPIRED_OID,
    FIN_ID,
    NO_ROLE_OID,
    OPS_ID,
    VIEWER_FAB,
    VIEWER_FIN,
    VIEWER_OPS,
    asset,
    audit_text,
    bearer_for,
)
from .test_catalog_access import _seed_principal as seed_principal  # pyright: ignore[reportPrivateUsage]
from .test_catalog_identity import STEWARD_FAB, STEWARD_FIN, STEWARD_OPS
from .world import Deployment, World, at, run

PREFIXES = {"canonical": "/api/v1/catalog/labels", "alias": "/catalog/labels"}
PREFIX_IDS = list(PREFIXES)
SECRET_LABEL = "ops-only-secret-label"


def _label(label_id: str) -> dict[str, Any]:
    return {
        "system": "purview",
        "label_kind": "tag",
        "label_id": label_id,
        "label_name": label_id,
        "source_asset_ref": None,
        "observed_at": "2026-12-01T08:00:00Z",
    }


def install(world: World) -> InMemoryCatalogRepository:
    repo = InMemoryCatalogRepository()
    scope = writer_scope()

    async def seed() -> None:
        await repo.create_entity(
            scope, asset("fin-ledger", FIN_ID, external_labels=[_label("fin-gold")])
        )
        await repo.create_entity(
            scope, asset("ops-ledger", OPS_ID, external_labels=[_label(SECRET_LABEL)])
        )

    run(seed())
    for dep in world.deployments.values():
        dep.app.state.catalog_repository = repo
        dep.app.state.catalog_clock = dep.clock.dt
        dep.app.state.audit_repository = dep.audit_repo
        dep.app.state.label_config_repository = InMemoryAdminConfigRepository(cloud="commercial")
    seed_principal(world["contoso"], NO_ROLE_OID, roles=())
    return repo


@pytest.fixture
def fresh(world: World) -> World:
    install(world)
    return world


def path(prefix: str, tail: str, domain: str = FIN_ID) -> str:
    return f"{PREFIXES[prefix]}/domains/{domain}/{tail}"


def entries() -> list[dict[str, Any]]:
    return [
        {
            "label_kind": "tag",
            "label_id": "fin-gold",
            "sensitivity_categories": ["financial"],
        }
    ]


def put(dep: Deployment, prefix: str, headers: dict[str, str], domain: str = FIN_ID) -> Any:
    return dep.client.put(
        path(prefix, "mappings/fin-map", domain),
        headers=headers,
        json={"system": "purview", "entries": entries()},
    )


def stored(dep: Deployment) -> Any:
    repo = dep.app.state.label_config_repository
    return run(repo.get("contoso", "label_mapping", "fin-map"))


def test_every_label_route_has_a_case() -> None:
    from fastapi.routing import APIRoute
    from neurosphere_api.catalog.labels import build_router

    served = {
        (r.path, m)
        for r in build_router().routes
        if isinstance(r, APIRoute)
        for m in sorted(r.methods or ())
    }
    assert served == {
        ("/domains/{domain}/status", "GET"),
        ("/domains/{domain}/mappings", "GET"),
        ("/domains/{domain}/unmapped", "GET"),
        ("/domains/{domain}/mappings/{mapping_id}", "PUT"),
    }


@pytest.mark.parametrize("prefix", PREFIX_IDS)
def test_a_steward_is_served_so_the_refusals_are_real(fresh: World, prefix: str) -> None:
    dep = fresh["contoso"]
    response = put(dep, prefix, dep.bearer(STEWARD_FIN))
    assert response.status_code == 201, response.text
    assert stored(dep) is not None
    assert "catalog.label_mapping_replace" in audit_text(dep)
    read = dep.client.get(path(prefix, "unmapped"), headers=dep.bearer(VIEWER_FIN))
    assert read.status_code == 200 and read.json()["items"] == []


@pytest.mark.parametrize("prefix", PREFIX_IDS)
@pytest.mark.parametrize("who", ["no-role", "expired"])
def test_no_role_and_expired_are_denied_everywhere(fresh: World, prefix: str, who: str) -> None:
    world = fresh
    dep = world["contoso"]
    if who == "expired":
        # An assignment that lapsed: the steward policy ends at minute 10.
        from neurosphere_core.auth.scope import PolicyRoleAssignment, Role

        seed_principal(
            dep,
            EXPIRED_OID,
            roles=(
                PolicyRoleAssignment(
                    assignment_id="ra-expiring",
                    role=Role.DOMAIN_STEWARD,
                    domain_ids=(FIN_ID,),
                    expires_at=at(10),
                ),
            ),
        )
        world.clock.advance(11)
    headers = bearer_for(dep, NO_ROLE_OID if who == "no-role" else EXPIRED_OID)
    responses = [put(dep, prefix, headers)] + [
        dep.client.get(path(prefix, tail), headers=headers)
        for tail in ("status", "mappings", "unmapped")
    ]
    for response in responses:
        assert response.status_code == 403, response.text
        assert response.json()["reason"] == "permission_missing"
        assert "fin-gold" not in response.text
    assert stored(dep) is None


@pytest.mark.parametrize("prefix", PREFIX_IDS)
def test_a_viewer_cannot_write(fresh: World, prefix: str) -> None:
    dep = fresh["contoso"]
    response = put(dep, prefix, dep.bearer(VIEWER_FIN))
    assert response.status_code == 403
    assert response.json()["reason"] == "permission_missing"
    assert stored(dep) is None


@pytest.mark.parametrize("prefix", PREFIX_IDS)
def test_a_steward_of_another_domain_writes_and_reads_nothing(fresh: World, prefix: str) -> None:
    dep = fresh["contoso"]
    ops = dep.bearer(STEWARD_OPS)
    response = put(dep, prefix, ops, FIN_ID)
    assert response.status_code == 403
    assert response.json()["reason"] == "domain_not_curatable"
    assert stored(dep) is None
    for tail in ("status", "mappings", "unmapped"):
        read = dep.client.get(path(prefix, tail, FIN_ID), headers=dep.bearer(VIEWER_OPS))
        assert read.status_code in (403, 404)
        assert "fin-gold" not in read.text


@pytest.mark.parametrize("prefix", PREFIX_IDS)
def test_the_operations_label_never_shows_for_the_finance_domain(fresh: World, prefix: str) -> None:
    dep = fresh["contoso"]
    for tail in ("status", "mappings", "unmapped"):
        read = dep.client.get(path(prefix, tail), headers=dep.bearer(VIEWER_FIN))
        assert read.status_code == 200, read.text
        assert SECRET_LABEL not in read.text
    assert SECRET_LABEL not in audit_text(dep)


@pytest.mark.parametrize("prefix", PREFIX_IDS)
def test_another_customer_sees_nothing_of_the_first(fresh: World, prefix: str) -> None:
    contoso = fresh["contoso"]
    assert put(contoso, prefix, contoso.bearer(STEWARD_FIN)).status_code == 201
    fab = fresh["fabrikam"]
    fab_fin = "commercial:fabrikam:catalog:domain:finance"
    for tail in ("mappings", "unmapped", "status"):
        read = fab.client.get(path(prefix, tail, fab_fin), headers=fab.bearer(VIEWER_FAB))
        assert "fin-gold" not in read.text
        assert "fin-map" not in read.text
    wrong = put(fab, prefix, fab.bearer(STEWARD_FAB), FIN_ID)
    assert wrong.status_code in (403, 404)
    assert stored(contoso) is not None  # contoso's own mapping is untouched
    assert (
        run(fab.app.state.label_config_repository.get("fabrikam", "label_mapping", "fin-map"))
        is None
    )


@pytest.mark.parametrize("prefix", PREFIX_IDS)
@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("customer_id", "fabrikam"),
        ("cloud", "government"),
        ("domain_id", OPS_ID),
    ],
)
def test_body_supplied_scope_is_ignored(fresh: World, prefix: str, field: str, value: str) -> None:
    dep = fresh["contoso"]
    response = dep.client.put(
        path(prefix, "mappings/fin-map"),
        headers=dep.bearer(STEWARD_FIN),
        json={"system": "purview", "entries": entries(), field: value},
    )
    assert response.status_code == 201, response.text
    doc = stored(dep)
    body = doc.body
    assert (body.cloud.root, body.customer_id.root, body.domain_id.root) == (
        "commercial",
        "contoso",
        FIN_ID,
    )
