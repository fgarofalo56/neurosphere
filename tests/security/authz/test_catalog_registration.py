"""ABAC negative suite for the catalog registration routes (PRP-76 item 7).

The suite world (``world.py``) serves the real router table, so the five routes are mounted at
their canonical ``/api/v1/catalog/...`` paths and at the ``/catalog/...`` aliases:

* ``GET  /versions`` and ``GET /versions/diff`` (``data.read``, audit ``catalog.versions``)
* ``POST /edge-assertions`` (``catalog.curate`` on the source entity's domain)
* ``GET  /undeclared-agents`` (``data.read``, audit ``catalog.undeclared``)
* ``GET  /completeness`` (``data.read``, audit ``catalog.completeness``)

One in-memory catalog (repository + revision store) is installed on every deployment, additively.
Per route (canonical and alias) and per dimension:

=====================================  ====================================================
Dimension                              Expected outcome
=====================================  ====================================================
no role                                403 ``permission_missing``, denial recorded
viewer (routes that need curate)       403 ``permission_missing``, denial recorded, nothing stored
steward / viewer of another domain     reads: 200 with nothing of the other domain (history of
                                       an unreadable entity: 404, same as a missing one);
                                       edge-assert: refused (404 ``source_not_found``), no write
wrong customer (other deployment)      reads: nothing; edge-assert: 403 ``scope_mismatch``
wrong cloud (Government ids)           reads: nothing; edge-assert: 403 ``scope_mismatch``
expired assignment                     403, denial recorded
body-/query-supplied scope keys        422 on the POST body (extra fields forbidden), 403 first
                                       for a caller with no role; a query string or header
                                       naming customer, cloud or domain changes nothing
=====================================  ====================================================

``test_catalog_registration_leak.py`` holds the two-domain leak proofs.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

import pytest
from neurosphere_api.catalog.edges.router import build_router as build_edges_router
from neurosphere_api.catalog.edges.service import edge_id_for
from neurosphere_api.catalog.revisions.router import build_router as build_versions_router
from neurosphere_api.catalog.undeclared.router import (
    build_completeness_router,
    build_undeclared_router,
)
from neurosphere_contracts.catalog.v1.owner import Owner
from neurosphere_core.auth.scope import PolicyRoleAssignment, Role
from neurosphere_core.catalog.repo import InMemoryCatalogRepository
from neurosphere_core.catalog.revisions import InMemoryRevisionStore, build_revision

from .test_agent_match import make_agent, writer_scope
from .test_catalog_access import (
    EXPIRED_OID,
    FIN_ID,
    GOV_FIN_ID,
    HR_ID,
    NO_ROLE_OID,
    NS,
    OPS_ID,
    SCOPE_FIELDS,
    VIEWER_FAB,
    VIEWER_FIN,
    VIEWER_OPS,
    assert_nothing_from,
    asset,
    audit_count,
    audit_text,
    bearer_for,
    example,
)
from .test_catalog_access import _seed_principal as seed_principal  # pyright: ignore[reportPrivateUsage]
from .world import Deployment, Who, World, at, build_world, run

STEWARD_FIN = Who("contoso", "finance", Role.DOMAIN_STEWARD)
STEWARD_OPS = Who("contoso", "operations", Role.DOMAIN_STEWARD)
STEWARD_FAB = Who("fabrikam", "finance", Role.DOMAIN_STEWARD)

FIN_AGENT = f"{NS}:foundry:agent:fin-agent"
OPS_AGENT = f"{NS}:foundry:agent:ops-agent"
FIN_DRAFT = f"{NS}:foundry:agent:fin-shadow"
OPS_DRAFT = f"{NS}:foundry:agent:ops-shadow"
FIN_GS = f"{NS}:foundry:grounding_source:fin-ledger"
OPS_GS = f"{NS}:foundry:grounding_source:ops-ledger"
FIN_OWNER = f"{NS}:foundry:owner:fin-team"
OPS_OWNER = f"{NS}:foundry:owner:ops-team"
MISSING_AGENT = f"{NS}:foundry:agent:does-not-exist"
GOV_AGENT = "government:contoso:foundry:agent:gov-agent"
GOV_OWNER = "government:contoso:foundry:owner:gov-team"
FAB_AGENT = "commercial:fabrikam:foundry:agent:fab-agent"
FAB_OWNER = "commercial:fabrikam:foundry:owner:fab-team"
#: Names that exist only in the operations domain; a finance caller must never see them.
OPS_FRAGMENTS = (OPS_AGENT, OPS_DRAFT, OPS_GS, OPS_OWNER, OPS_ID)
FIN_FRAGMENTS = (FIN_AGENT, FIN_DRAFT, FIN_GS, FIN_OWNER, FIN_ID)

VERSIONS = "/api/v1/catalog/versions"
VERSIONS_ALIAS = "/catalog/versions"
EDGES = "/api/v1/catalog/edge-assertions"
EDGES_ALIAS = "/catalog/edge-assertions"
UNDECLARED = "/api/v1/catalog/undeclared-agents"
UNDECLARED_ALIAS = "/catalog/undeclared-agents"
COMPLETENESS = "/api/v1/catalog/completeness"
COMPLETENESS_ALIAS = "/catalog/completeness"


@dataclass(frozen=True)
class Route:
    name: str
    method: str
    path: str
    params: dict[str, str] | None = None
    body: dict[str, Any] | None = None


def _routes(
    versions: str, diff: str, edges: str, undeclared: str, completeness: str
) -> tuple[Route, ...]:
    return (
        Route("versions", "GET", versions, params={"entity_id": FIN_AGENT}),
        Route("diff", "GET", diff, params={"entity_id": FIN_AGENT, "from": "1", "to": "2"}),
        Route(
            "edge-assert",
            "POST",
            edges,
            body={"relation_type": "reads", "source_id": FIN_AGENT, "target_id": FIN_GS},
        ),
        Route("undeclared", "GET", undeclared),
        Route("completeness", "GET", completeness),
    )


CANONICAL = _routes(VERSIONS, VERSIONS + "/diff", EDGES, UNDECLARED, COMPLETENESS)
ALIASED = _routes(
    VERSIONS_ALIAS,
    VERSIONS_ALIAS + "/diff",
    EDGES_ALIAS,
    UNDECLARED_ALIAS,
    COMPLETENESS_ALIAS,
)
ROUTES = CANONICAL + ALIASED


def _ids(routes: tuple[Route, ...]) -> list[Any]:
    return [
        pytest.param(r, id=f"{r.name}-{'alias' if r.path.startswith('/catalog') else 'canonical'}")
        for r in routes
    ]


VARIANTS = _ids(ROUTES)
READ_VARIANTS = _ids(tuple(r for r in ROUTES if r.method == "GET"))
HISTORY_VARIANTS = _ids(tuple(r for r in ROUTES if r.name in ("versions", "diff")))
LIST_VARIANTS = _ids(tuple(r for r in ROUTES if r.name in ("undeclared", "completeness")))
EDGE_VARIANTS = _ids(tuple(r for r in ROUTES if r.name == "edge-assert"))
AUDITED = {
    "versions": "catalog.versions",
    "diff": "catalog.versions",
    "undeclared": "catalog.undeclared",
    "completeness": "catalog.completeness",
}


def _draft(name: str, domain: str) -> Any:
    agent = make_agent(name, domain, tags=["t"], description=f"{name} shadow agent")
    raw = agent.model_dump(mode="json")
    raw.update(
        lifecycle_status="draft",
        attributes={"discovered_from": "telemetry", "discovery_rule": "span-agent-invoke"},
    )
    return type(agent).model_validate(raw)


def _owner(name: str, domain_id: str) -> Owner:
    raw = example("owner.minimal-and-typical.json")
    raw.update(
        id=f"{NS}:foundry:owner:{name}",
        domain_id=domain_id,
        version=1,
        etag="caller-etag",
        display_name=f"Owner {name}",
    )
    return Owner.model_validate(raw)


@dataclass
class RegistrationWorld:
    world: World
    repo: InMemoryCatalogRepository
    revisions: InMemoryRevisionStore


def install(world: World) -> RegistrationWorld:
    """Seed one catalog (contoso, two domains) plus revisions; serve it from EVERY deployment.

    The fabrikam deployment shares the same stores on purpose: its callers must see none of
    contoso's data because of the scope, not because of an empty store.
    """
    repo = InMemoryCatalogRepository()
    revisions = InMemoryRevisionStore()
    scope = writer_scope()
    fin_agent = make_agent("fin-agent", "finance", tags=["t"], description="fin agent")
    ops_agent = make_agent("ops-agent", "operations", tags=["t"], description="ops agent")

    async def seed() -> None:
        for entity in (
            fin_agent,
            ops_agent,
            _draft("fin-shadow", "finance"),
            _draft("ops-shadow", "operations"),
            asset("fin-ledger", FIN_ID),
            asset("ops-ledger", OPS_ID),
            _owner("fin-team", FIN_ID),
            _owner("ops-team", OPS_ID),
        ):
            await repo.create_entity(scope, entity)
        for agent in (fin_agent, ops_agent):
            first = await repo.get_entity(scope, agent.id)
            assert first is not None
            await revisions.append(
                scope,
                build_revision(
                    first,
                    operation="create",
                    previous=None,
                    recorded_by=None,
                    recorded_at=at(0),
                ),
            )
            raw = first.model_dump(mode="json")
            raw["capabilities"] = ["invoice.reconcile", "new.cap"]
            changed = type(first).model_validate(raw)
            second = await repo.update_entity(scope, changed, first.etag.root)
            await revisions.append(
                scope,
                build_revision(
                    second,
                    operation="update",
                    previous=first,
                    recorded_by=None,
                    recorded_at=at(1),
                ),
            )

    run(seed())
    for dep in world.deployments.values():
        dep.app.state.catalog_repository = repo
        dep.app.state.catalog_revisions = revisions
        dep.app.state.catalog_clock = dep.clock.dt
        dep.app.state.audit_repository = dep.audit_repo
    seed_principal(world["contoso"], NO_ROLE_OID, roles=())
    expiring = PolicyRoleAssignment(
        assignment_id="ra-expiring", role=Role.VIEWER, domain_ids=(FIN_ID,), expires_at=at(10)
    )
    seed_principal(world["contoso"], EXPIRED_OID, roles=(expiring,))
    return RegistrationWorld(world=world, repo=repo, revisions=revisions)


@pytest.fixture(scope="module")
def rworld() -> RegistrationWorld:
    """One shared world for the read-only and refusal cases (the suite's ``ro_world`` pattern):
    they only append audit records, which every test reads as a before/after diff, and assert
    that a refused write stored nothing. Building a world costs about 2.4 s, so a fresh one per
    case pushed the CI ``python tests (tests)`` shard past its 30-minute limit."""
    return install(build_world())


@pytest.fixture
def fresh_rworld(world: World) -> RegistrationWorld:
    """A private world for the cases that mutate it (clock, a seeded principal, a stored edge)."""
    return install(world)


def call(
    dep: Deployment,
    route: Route,
    headers: dict[str, str],
    *,
    body: dict[str, Any] | None = None,
    params: dict[str, str] | None = None,
) -> Any:
    merged = {**(route.params or {}), **(params or {})} or None
    payload = body if body is not None else route.body
    return dep.client.request(
        route.method, route.path, headers=headers, json=payload, params=merged
    )


def assert_denied(dep: Deployment, route: Route, headers: dict[str, str]) -> Any:
    attempts, audited = len(dep.recorder.attempts), audit_count(dep)
    response = call(dep, route, headers)
    assert response.status_code == 403, f"{route.name}: {response.status_code} {response.text}"
    assert len(dep.recorder.attempts) == attempts + 1, "no denial was recorded"
    assert audit_count(dep) == audited + 1, "the denial record was not persisted"
    assert dep.recorder.attempts[-1].reason == response.json()["reason"]
    for fragment in ("fin-agent", "fin-shadow", "fin-ledger", "Agent fin-agent"):
        assert fragment not in response.text
    return response


def _anonymous(payload: dict[str, Any]) -> dict[str, Any]:
    """An error body without the per-request correlation id."""
    return {k: v for k, v in payload.items() if k != "correlation_id"}


def stored_edge(rworld: RegistrationWorld, relation: str, source: str, target: str) -> Any:
    segments = source.split(":")
    edge_id = edge_id_for(segments[0], segments[1], segments[2], relation, source, target)
    return run(rworld.repo.get_edge(writer_scope(), edge_id))


def test_every_route_in_the_inventory_has_a_case() -> None:
    from fastapi.routing import APIRoute

    served: set[tuple[str, str]] = set()
    for prefix, router in (
        (VERSIONS, build_versions_router()),
        (EDGES, build_edges_router()),
        (UNDECLARED, build_undeclared_router()),
        (COMPLETENESS, build_completeness_router()),
    ):
        for r in router.routes:
            if isinstance(r, APIRoute):
                served.update((prefix + r.path, m) for m in sorted(r.methods or ()))
    cases = {(r.path, r.method) for r in CANONICAL}
    assert served == cases


@pytest.mark.parametrize("route", VARIANTS)
def test_no_role(rworld: RegistrationWorld, route: Route) -> None:
    dep = rworld.world["contoso"]
    response = assert_denied(dep, route, bearer_for(dep, NO_ROLE_OID))
    assert response.json()["reason"] == "permission_missing", response.text


@pytest.mark.parametrize("route", VARIANTS)
def test_no_token_is_unauthorized(rworld: RegistrationWorld, route: Route) -> None:
    dep = rworld.world["contoso"]
    before = audit_count(dep)
    response = call(dep, route, {})
    assert response.status_code == 401, response.text
    assert audit_count(dep) == before


@pytest.mark.parametrize("route", VARIANTS)
def test_expired_assignment(fresh_rworld: RegistrationWorld, route: Route) -> None:
    rworld = fresh_rworld  # advances the clock
    dep = rworld.world["contoso"]
    rworld.world.clock.advance(11)  # the viewer assignment lapsed
    response = assert_denied(dep, route, bearer_for(dep, EXPIRED_OID))
    assert response.json()["reason"] == "permission_missing", response.text


@pytest.mark.parametrize("route", EDGE_VARIANTS)
def test_viewer_cannot_assert_an_edge(rworld: RegistrationWorld, route: Route) -> None:
    """A viewer holds data.read but not catalog.curate: refused, nothing stored."""
    dep = rworld.world["contoso"]
    response = assert_denied(dep, route, dep.bearer(VIEWER_FIN))
    assert response.json()["reason"] == "permission_missing", response.text
    assert stored_edge(rworld, "reads", FIN_AGENT, FIN_GS) is None


@pytest.mark.parametrize("route", EDGE_VARIANTS)
def test_steward_of_another_domain_cannot_assert(rworld: RegistrationWorld, route: Route) -> None:
    """An operations steward naming a finance source: the source is outside the scope, the
    request is refused with a denial record and no edge is stored."""
    dep = rworld.world["contoso"]
    audited = audit_count(dep)
    response = call(dep, route, dep.bearer(STEWARD_OPS))
    # The source is loaded with the caller's scope first, so an unreadable source is the same
    # 404 as a missing one (no existence leak), never a 403 that confirms it exists.
    assert response.status_code == 404, response.text
    assert response.json()["reason"] == "source_not_found", response.text
    assert audit_count(dep) == audited + 1, "the refusal wrote no denial record"
    assert stored_edge(rworld, "reads", FIN_AGENT, FIN_GS) is None
    assert_nothing_from(response.json(), FIN_GS, "Asset fin-ledger")


@pytest.mark.parametrize("route", EDGE_VARIANTS)
def test_steward_cannot_assert_from_a_readable_but_uncuratable_domain(
    fresh_rworld: RegistrationWorld, route: Route
) -> None:
    """A steward of finance who only READS operations cannot curate the operations source."""
    rworld = fresh_rworld  # seeds a principal
    dep = rworld.world["contoso"]
    seed_principal(
        dep,
        "a1b2c3d4-0000-4000-8000-00000000f076",
        roles=(
            PolicyRoleAssignment(
                assignment_id="ra-steward", role=Role.DOMAIN_STEWARD, domain_ids=(FIN_ID,)
            ),
            PolicyRoleAssignment(assignment_id="ra-viewer", role=Role.VIEWER, domain_ids=(OPS_ID,)),
        ),
        memberships=(FIN_ID, OPS_ID),
    )
    body = {"relation_type": "reads", "source_id": OPS_AGENT, "target_id": OPS_GS}
    audited = audit_count(dep)
    response = call(dep, route, bearer_for(dep, "a1b2c3d4-0000-4000-8000-00000000f076"), body=body)
    assert response.status_code == 403, response.text
    assert response.json()["reason"] == "domain_not_curatable"
    assert audit_count(dep) == audited + 1
    assert stored_edge(rworld, "reads", OPS_AGENT, OPS_GS) is None


@pytest.mark.parametrize("route", EDGE_VARIANTS)
@pytest.mark.parametrize(
    ("source", "target"),
    [
        (FAB_AGENT, FAB_OWNER),
        (FIN_AGENT, FAB_OWNER),
        (FAB_AGENT, FIN_OWNER),
    ],
    ids=["both-other-customer", "target-other-customer", "source-other-customer"],
)
def test_edge_assert_naming_another_customer(
    rworld: RegistrationWorld, route: Route, source: str, target: str
) -> None:
    """Ids of another customer are 403 scope_mismatch, with a denial record, nothing stored."""
    dep = rworld.world["contoso"]
    audited = audit_count(dep)
    body = {"relation_type": "owned_by", "source_id": source, "target_id": target}
    response = call(dep, route, dep.bearer(STEWARD_FIN), body=body)
    assert response.status_code == 403, response.text
    assert response.json()["reason"] == "scope_mismatch"
    assert audit_count(dep) == audited + 1
    if source == FIN_AGENT:
        assert stored_edge(rworld, "owned_by", source, target) is None


@pytest.mark.parametrize("route", EDGE_VARIANTS)
def test_edge_assert_wrong_customer_deployment(rworld: RegistrationWorld, route: Route) -> None:
    """A fabrikam steward naming contoso ids (same shared store): 403, nothing stored."""
    fab = rworld.world["fabrikam"]
    audited = audit_count(fab)
    response = call(fab, route, fab.bearer(STEWARD_FAB))
    assert response.status_code == 403, response.text
    assert response.json()["reason"] == "scope_mismatch"
    assert audit_count(fab) == audited + 1
    assert stored_edge(rworld, "reads", FIN_AGENT, FIN_GS) is None
    assert_nothing_from(response.json(), "Asset fin-ledger")


@pytest.mark.parametrize("route", EDGE_VARIANTS)
@pytest.mark.parametrize(
    ("source", "target"),
    [(GOV_AGENT, GOV_OWNER), (FIN_AGENT, GOV_OWNER), (GOV_AGENT, FIN_OWNER)],
    ids=["both-government", "target-government", "source-government"],
)
def test_edge_assert_wrong_cloud(
    rworld: RegistrationWorld, route: Route, source: str, target: str
) -> None:
    dep = rworld.world["contoso"]
    audited = audit_count(dep)
    body = {"relation_type": "owned_by", "source_id": source, "target_id": target}
    response = call(dep, route, dep.bearer(STEWARD_FIN), body=body)
    assert response.status_code == 403, response.text
    assert response.json()["reason"] == "scope_mismatch"
    assert audit_count(dep) == audited + 1


@pytest.mark.parametrize("route", EDGE_VARIANTS)
@pytest.mark.parametrize(
    ("body", "reason"),
    [
        (
            {"relation_type": "invokes", "source_id": FIN_AGENT, "target_id": FIN_GS},
            "relation_not_allowed",
        ),
        (
            {"relation_type": "reads", "source_id": FIN_GS, "target_id": FIN_GS},
            "source_type_not_allowed",
        ),
        (
            {"relation_type": "reads", "source_id": FIN_AGENT, "target_id": FIN_OWNER},
            "target_type_not_allowed",
        ),
    ],
    ids=["relation", "source-type", "target-type"],
)
def test_edge_assert_allowlist_is_enforced(
    rworld: RegistrationWorld, route: Route, body: dict[str, Any], reason: str
) -> None:
    dep = rworld.world["contoso"]
    audited = audit_count(dep)
    response = call(dep, route, dep.bearer(STEWARD_FIN), body=body)
    assert response.status_code == 422, response.text
    assert response.json()["reason"] == reason
    assert audit_count(dep) == audited + 1
    assert stored_edge(rworld, body["relation_type"], FIN_AGENT, FIN_GS) is None


@pytest.mark.parametrize("route", EDGE_VARIANTS)
def test_edge_assert_control_is_served_and_idempotent(
    fresh_rworld: RegistrationWorld, route: Route
) -> None:
    """The in-scope steward IS served (so the refusals above are real) and a repeat is the same
    edge."""
    rworld = fresh_rworld  # stores an edge
    dep = rworld.world["contoso"]
    first = call(dep, route, dep.bearer(STEWARD_FIN))
    assert first.status_code in (200, 201), first.text
    assert first.json()["created"] is True and first.status_code == 201
    assert stored_edge(rworld, "reads", FIN_AGENT, FIN_GS) is not None
    again = call(dep, route, dep.bearer(STEWARD_FIN))
    assert again.status_code == 200 and again.json()["created"] is False
    assert again.json()["edge"]["id"] == first.json()["edge"]["id"]


@pytest.mark.parametrize("route", EDGE_VARIANTS)
@pytest.mark.parametrize("field,value", SCOPE_FIELDS, ids=[f for f, _ in SCOPE_FIELDS])
def test_edge_assert_body_supplied_scope_is_refused(
    rworld: RegistrationWorld, route: Route, field: str, value: Any
) -> None:
    """Request models forbid extra fields: 422, nothing stored, nothing audited."""
    dep = rworld.world["contoso"]
    audited = audit_count(dep)
    attempts = len(dep.recorder.attempts)
    body = {**(route.body or {}), field: value}
    response = call(dep, route, dep.bearer(STEWARD_FIN), body=body)
    assert response.status_code == 422, response.text
    assert audit_count(dep) == audited
    assert len(dep.recorder.attempts) == attempts
    assert stored_edge(rworld, "reads", FIN_AGENT, FIN_GS) is None


@pytest.mark.parametrize("route", EDGE_VARIANTS)
def test_edge_assert_body_scope_does_not_reach_a_caller_without_a_role(
    rworld: RegistrationWorld, route: Route
) -> None:
    dep = rworld.world["contoso"]
    body = {**(route.body or {}), "customer_id": "fabrikam", "domain_id": FIN_ID}
    attempts = len(dep.recorder.attempts)
    response = call(dep, route, bearer_for(dep, NO_ROLE_OID), body=body)
    assert response.status_code == 403, response.text
    assert len(dep.recorder.attempts) == attempts + 1


@pytest.mark.parametrize("route", HISTORY_VARIANTS)
def test_history_of_another_domain_is_not_found(rworld: RegistrationWorld, route: Route) -> None:
    """An operations viewer asking for finance history gets the 404 of a missing entity."""
    dep = rworld.world["contoso"]
    attempts = len(dep.recorder.attempts)
    audited = audit_count(dep)
    response = call(dep, route, dep.bearer(VIEWER_OPS))
    missing = call(dep, route, dep.bearer(VIEWER_OPS), params={"entity_id": MISSING_AGENT})
    assert response.status_code == missing.status_code == 404, response.text
    assert _anonymous(response.json()) == _anonymous(missing.json())
    assert len(dep.recorder.attempts) == attempts, "a permitted read recorded a denial"
    assert audit_count(dep) == audited
    assert_nothing_from(response.json(), *FIN_FRAGMENTS)


@pytest.mark.parametrize("route", HISTORY_VARIANTS)
def test_history_wrong_customer(rworld: RegistrationWorld, route: Route) -> None:
    fab = rworld.world["fabrikam"]
    audited = audit_count(fab)
    response = call(fab, route, fab.bearer(VIEWER_FAB))
    assert response.status_code == 404, response.text
    assert audit_count(fab) == audited
    assert_nothing_from(response.json(), "contoso", *FIN_FRAGMENTS)


@pytest.mark.parametrize("route", HISTORY_VARIANTS)
def test_history_wrong_cloud(rworld: RegistrationWorld, route: Route) -> None:
    dep = rworld.world["contoso"]
    response = call(dep, route, dep.bearer(VIEWER_FIN), params={"entity_id": GOV_AGENT})
    assert response.status_code == 404, response.text
    assert_nothing_from(response.json(), "government")


@pytest.mark.parametrize("route", LIST_VARIANTS)
def test_list_routes_other_domain_sees_nothing_of_it(
    rworld: RegistrationWorld, route: Route
) -> None:
    """An operations viewer gets 200 with only operations rows, never a denial."""
    dep = rworld.world["contoso"]
    attempts = len(dep.recorder.attempts)
    response = call(dep, route, dep.bearer(VIEWER_OPS))
    assert response.status_code == 200, response.text
    assert len(dep.recorder.attempts) == attempts
    assert_nothing_from(response.json(), *FIN_FRAGMENTS)
    if route.name == "undeclared":
        assert [i["entity_id"] for i in response.json()["items"]] == [OPS_DRAFT]
    else:
        assert response.json()["total"] == 1


@pytest.mark.parametrize("route", _ids(tuple(r for r in ROUTES if r.name == "undeclared")))
def test_undeclared_naming_the_other_domain_is_empty(
    rworld: RegistrationWorld, route: Route
) -> None:
    """The optional domain_id can only narrow: an operations viewer naming finance gets nothing."""
    dep = rworld.world["contoso"]
    response = call(dep, route, dep.bearer(VIEWER_OPS), params={"domain_id": FIN_ID})
    assert response.status_code == 200, response.text
    assert response.json()["items"] == []
    assert_nothing_from(response.json(), *FIN_FRAGMENTS)


@pytest.mark.parametrize("route", LIST_VARIANTS)
def test_list_routes_wrong_customer(rworld: RegistrationWorld, route: Route) -> None:
    fab = rworld.world["fabrikam"]
    response = call(fab, route, fab.bearer(VIEWER_FAB))
    assert response.status_code == 200, response.text
    payload = response.json()
    assert_nothing_from(payload, "contoso", *FIN_FRAGMENTS, *OPS_FRAGMENTS)
    if route.name == "undeclared":
        assert payload["items"] == []
    else:
        assert payload["total"] == 0
        assert payload["ratio"] is None
        for metric in payload["metrics"].values():
            assert metric["ratio"] is None, payload


@pytest.mark.parametrize("route", LIST_VARIANTS)
def test_list_routes_wrong_cloud(rworld: RegistrationWorld, route: Route) -> None:
    dep = rworld.world["contoso"]
    params = {"domain_id": GOV_FIN_ID} if route.name == "undeclared" else None
    response = call(dep, route, dep.bearer(VIEWER_FIN), params=params)
    assert response.status_code == 200, response.text
    assert_nothing_from(response.json(), "government")
    if route.name == "undeclared":
        assert response.json()["items"] == []


@pytest.mark.parametrize("route", READ_VARIANTS)
def test_query_string_and_header_scope_is_ignored(rworld: RegistrationWorld, route: Route) -> None:
    """The query-string (and header) equivalent of body scope fields changes nothing."""
    dep = rworld.world["contoso"]
    headers = dep.bearer(VIEWER_FIN)
    plain = call(dep, route, headers)
    attempts = len(dep.recorder.attempts)
    spoofed = call(
        dep,
        route,
        {**headers, "X-Customer-Id": "fabrikam", "X-Domain-Id": OPS_ID, "X-Cloud": "government"},
        params={"customer_id": "fabrikam", "cloud": "government", "domain_ids": HR_ID},
    )
    assert plain.status_code == spoofed.status_code, spoofed.text
    assert spoofed.json() == plain.json()
    assert len(dep.recorder.attempts) == attempts
    assert_nothing_from(spoofed.json(), *OPS_FRAGMENTS)


@pytest.mark.parametrize("route", READ_VARIANTS)
def test_the_in_scope_control_is_served(rworld: RegistrationWorld, route: Route) -> None:
    """The same routes serve an in-scope viewer (so the refusals above are real) and audit it."""
    dep = rworld.world["contoso"]
    before = audit_count(dep)
    response = call(dep, route, dep.bearer(VIEWER_FIN))
    assert response.status_code == 200, response.text
    assert audit_count(dep) == before + 1
    payload = response.json()
    if route.name == "versions":
        assert [i["revision"]["entity_version"] for i in payload["items"]] == [2, 1]
    elif route.name == "diff":
        assert "new.cap" in json.dumps(payload)
    elif route.name == "undeclared":
        assert [i["entity_id"] for i in payload["items"]] == [FIN_DRAFT]
    else:
        assert payload["total"] == 1
    assert audit_text(dep).count(AUDITED[route.name]) >= 1
