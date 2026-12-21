"""Route inventory: every non-public route declares a permission via ``require``; the public
allowlist is exact (probes, plus OpenAPI/docs only when configured)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Annotated

import pytest
from fastapi import APIRouter, Depends, FastAPI, WebSocket
from neurosphere_api.app import create_app
from neurosphere_api.authz import (
    PERMISSION_MARKER,
    PRODUCER_AUTHENTICATED_PATHS,
    PUBLIC_PATHS,
    configure_authz,
    current_scope,
    public_paths_for,
    require,
    route_inventory,
    undeclared_routes,
    verify_route_permissions,
)
from neurosphere_api.authz.routes import GATEWAY_AUTHENTICATED_WEBSOCKETS
from neurosphere_core.auth.scope import InMemoryPolicyRepository, Permission
from neurosphere_core.cloud import Settings
from neurosphere_core.errors import InvalidSchemaError
from neurosphere_core.scope import IdentityScope
from starlette.requests import HTTPConnection

from .authz_helpers import FakeClock, make_app, make_deriver, make_validator

DOCS = {"/openapi.json", "/docs", "/docs/oauth2-redirect", "/redoc"}


def test_factory_app_has_no_undeclared_routes() -> None:
    app = create_app(Settings(env="local"))
    assert undeclared_routes(app) == ()
    public = {e.path for e in route_inventory(app) if e.public}
    assert public == set(PUBLIC_PATHS) | DOCS
    producer = {e.path for e in route_inventory(app) if e.producer_authenticated}
    assert producer == set(PRODUCER_AUTHENTICATED_PATHS)
    assert not any(e.public for e in route_inventory(app) if e.producer_authenticated)
    verify_route_permissions(app)


def test_producer_authenticated_paths_are_exact() -> None:
    assert PRODUCER_AUTHENTICATED_PATHS == {
        "/api/v1/ingest/otlp/traces",
        "/api/v1/ingest/otlp/metrics",
        "/api/v1/ingest/events",
        # Deprecated alias of the same router for one release (PRP-29 item 4).
        "/v1/ingest/otlp/traces",
        "/v1/ingest/otlp/metrics",
        "/v1/ingest/events",
        # PRP-111: opt-in content push and capture scope, both forms.
        "/api/v1/ingest/interactions",
        "/api/v1/ingest/capture-scope",
        "/v1/ingest/interactions",
        "/v1/ingest/capture-scope",
        # PRP-114: the workload decision API (one form, no alias).
        "/api/v1/governance/decide",
    }
    assert not PRODUCER_AUTHENTICATED_PATHS & public_paths_for(FastAPI())


def _ingest_router(*, extra_post: bool = False, get_on_listed: bool = False) -> APIRouter:
    router = APIRouter()

    @router.post("/otlp/traces")
    async def traces() -> dict[str, str]:
        return {}

    if extra_post:

        @router.post("/other")
        async def other() -> dict[str, str]:
            return {}

    if get_on_listed:

        @router.get("/events")
        async def events() -> dict[str, str]:
            return {}

    return router


def test_producer_authenticated_route_is_compliant_not_public() -> None:
    app = make_app(routers={"/v1/ingest": _ingest_router()})
    entry = next(e for e in route_inventory(app) if e.path == "/v1/ingest/otlp/traces")
    assert entry.producer_authenticated
    assert not entry.public
    assert entry.permissions == ()
    assert entry.compliant
    assert undeclared_routes(app) == ()


def test_unlisted_ingest_route_is_flagged() -> None:
    app = make_app(routers={"/v1/ingest": _ingest_router(extra_post=True)})
    assert {e.path for e in undeclared_routes(app)} == {"/v1/ingest/other"}


def test_get_on_listed_ingest_path_is_flagged() -> None:
    app = make_app(routers={"/v1/ingest": _ingest_router(get_on_listed=True)})
    flagged = undeclared_routes(app)
    assert [(e.path, e.methods) for e in flagged] == [("/v1/ingest/events", ("GET",))]


def test_mounted_app_on_producer_path_is_flagged() -> None:
    app = make_app()
    app.mount("/v1/ingest/events", FastAPI())
    assert "/v1/ingest/events" in {e.path for e in undeclared_routes(app)}


def test_test_routes_all_declare_permissions() -> None:
    app = make_app()
    assert undeclared_routes(app) == ()
    declared = {(e.path, e.methods): e.permissions for e in route_inventory(app) if not e.public}
    assert declared[("/t/config", ("POST",))] == ("config.manage",)
    assert declared[("/t/data", ("GET",))] == ("data.read",)


def _undeclared(router: APIRouter) -> None:
    @router.get("/leak")
    async def leak() -> dict[str, str]:
        return {}


def _authn_only(router: APIRouter) -> None:
    @router.get("/me")
    async def me(scope: Annotated[IdentityScope, Depends(current_scope)]) -> dict[str, str]:
        return {}


def _post_undeclared(router: APIRouter) -> None:
    @router.post("/write")
    async def write() -> dict[str, str]:
        return {}


def _websocket_undeclared(router: APIRouter) -> None:
    @router.websocket("/ws")
    async def ws(websocket: WebSocket) -> None:
        await websocket.close()


def _near_public(router: APIRouter) -> None:
    @router.get("/details")
    async def details() -> dict[str, str]:
        return {}


def _decorator_dep(router: APIRouter) -> None:
    @router.get("/a", dependencies=[Depends(require(Permission.DATA_READ))])
    async def a() -> dict[str, str]:
        return {}


def _param_dep(router: APIRouter) -> None:
    @router.get("/b")
    async def b(
        scope: Annotated[IdentityScope, Depends(require(Permission.DATA_EXPORT))],
    ) -> dict[str, str]:
        return {}


async def _curate_loader(
    scope: Annotated[IdentityScope, Depends(require(Permission.CATALOG_CURATE))],
) -> str:
    return "x"


def _nested_dep(router: APIRouter) -> None:
    @router.put("/c")
    async def c(value: Annotated[str, Depends(_curate_loader)]) -> dict[str, str]:
        return {}


# (name, router builder, router-level permission, expected undeclared paths)
CASES: list[tuple[str, Callable[[APIRouter], None], Permission | None, set[str]]] = [
    ("undeclared_get", _undeclared, None, {"/x/leak"}),
    ("authentication_is_not_a_permission", _authn_only, None, {"/x/me"}),
    ("undeclared_post", _post_undeclared, None, {"/x/write"}),
    ("undeclared_websocket", _websocket_undeclared, None, {"/x/ws"}),
    ("decorator_dependency", _decorator_dep, None, set()),
    ("parameter_dependency", _param_dep, None, set()),
    ("nested_dependency", _nested_dep, None, set()),
    ("router_level_dependency", _undeclared, Permission.DATA_READ, set()),
]


@pytest.mark.parametrize(
    ("builder", "router_permission", "expected"),
    [c[1:] for c in CASES],
    ids=[c[0] for c in CASES],
)
def test_inventory_flags_routes_without_permission(
    builder: Callable[[APIRouter], None],
    router_permission: Permission | None,
    expected: set[str],
) -> None:
    deps = [Depends(require(router_permission))] if router_permission else None
    router = APIRouter(dependencies=deps)
    builder(router)
    app = make_app(routers={"/x": router})
    assert {e.path for e in undeclared_routes(app)} == expected
    if expected:
        with pytest.raises(InvalidSchemaError) as info:
            verify_route_permissions(app)
        assert info.value.reason == "route_without_permission"
    else:
        verify_route_permissions(app)


def _marker(permission: Permission) -> Callable[[HTTPConnection], None]:
    def marker(connection: HTTPConnection) -> None:
        return None

    setattr(marker, PERMISSION_MARKER, permission)
    return marker


def _websocket_app(prefix: str, *, permission: Permission | None) -> FastAPI:
    router = APIRouter()
    deps = [Depends(_marker(permission))] if permission else None

    @router.websocket("/ws", dependencies=deps)
    async def ws(websocket: WebSocket) -> None:
        await websocket.close()

    return make_app(routers={prefix: router})


def test_websocket_marker_alone_is_not_enough() -> None:
    # A permission marker cannot authorize a handshake: off the gateway allowlist it is flagged.
    app = _websocket_app("/x", permission=Permission.DATA_READ)
    flagged = undeclared_routes(app)
    assert [(e.path, e.methods, e.permissions) for e in flagged] == [
        ("/x/ws", ("WEBSOCKET",), ("data.read",))
    ]


def test_gateway_websocket_needs_its_declared_permission() -> None:
    prefix = "/api/v1/realtime"
    assert f"{prefix}/ws" in GATEWAY_AUTHENTICATED_WEBSOCKETS
    assert undeclared_routes(_websocket_app(prefix, permission=Permission.DATA_READ)) == ()
    for wrong in (None, Permission.CONFIG_MANAGE):
        flagged = undeclared_routes(_websocket_app(prefix, permission=wrong))
        assert {e.path for e in flagged} == {f"{prefix}/ws"}


@pytest.mark.parametrize("path", ["/healthz", "/mcp"])
def test_http_allowlists_never_cover_a_websocket(path: str) -> None:
    app = make_app()

    @app.websocket(path)
    async def ws(websocket: WebSocket) -> None:
        await websocket.close()

    assert (path, ("WEBSOCKET",)) in {(e.path, e.methods) for e in undeclared_routes(app)}


def test_gateway_websocket_entries_are_exact_and_reasoned() -> None:
    for path, guard in GATEWAY_AUTHENTICATED_WEBSOCKETS.items():
        assert path.startswith("/") and not any(c in path for c in "{}*")
        assert isinstance(guard.permission, Permission)
        assert guard.reason.strip()
    assert not set(GATEWAY_AUTHENTICATED_WEBSOCKETS) & public_paths_for(FastAPI())


def test_near_public_path_is_not_public() -> None:
    router = APIRouter()
    _near_public(router)
    app = make_app(routers={"/healthz": router})
    assert {e.path for e in undeclared_routes(app)} == {"/healthz/details"}


def test_include_time_dependency_counts() -> None:
    router = APIRouter()
    _undeclared(router)
    app = FastAPI()
    app.include_router(router, prefix="/inc", dependencies=[Depends(require(Permission.DATA_READ))])
    entries = {e.path: e for e in route_inventory(app)}
    assert entries["/inc/leak"].permissions == ("data.read",)
    assert undeclared_routes(app) == ()


def test_docs_are_public_only_when_configured() -> None:
    app = FastAPI(openapi_url=None)
    assert public_paths_for(app) == PUBLIC_PATHS

    @app.get("/openapi.json")
    async def fake_schema() -> dict[str, str]:
        return {}

    @app.get("/docs")
    async def fake_docs() -> dict[str, str]:
        return {}

    assert {e.path for e in undeclared_routes(app)} == {"/openapi.json", "/docs"}


def test_mounted_sub_application_is_never_public() -> None:
    app = make_app()
    app.mount("/healthz", FastAPI())
    app.mount("/static", FastAPI())
    undeclared = {e.path for e in undeclared_routes(app)}
    assert {"/healthz", "/static"} <= undeclared


def test_configured_extra_public_paths_are_used_by_default() -> None:
    router = APIRouter()

    @router.get("")
    async def metrics() -> dict[str, str]:
        return {}

    app = make_app(routers={"/metrics": router})
    assert {e.path for e in undeclared_routes(app)} == {"/metrics"}
    clock = FakeClock()
    configure_authz(
        app,
        authenticator=make_validator(clock),
        scope_source=make_deriver(InMemoryPolicyRepository(), clock),
        extra_public_paths=["/metrics"],
    )
    assert undeclared_routes(app) == ()


@pytest.mark.parametrize("bad", ["metrics", "/x/{id}", "/x*", "/a/{rest:path}"])
def test_extra_public_paths_must_be_exact(bad: str) -> None:
    with pytest.raises(InvalidSchemaError):
        public_paths_for(FastAPI(), extra=[bad])


def test_identity_admin_routes_declare_their_permissions() -> None:
    """PRP-39: policy routes need policy.manage, revocation routes revocation.manage."""
    app = create_app(Settings(env="local"))
    base = "/api/v1/admin/identity/principals"
    found = {
        (e.path, m): e.permissions
        for e in route_inventory(app)
        if e.path.startswith(base)
        for m in e.methods
    }
    policy = ("policy.manage",)
    revocation = ("revocation.manage",)
    principal = f"{base}/{{principal_id}}"
    assert found == {
        (base, "GET"): policy,
        (principal, "GET"): policy,
        (f"{principal}/role-assignments/{{assignment_id}}", "PUT"): policy,
        (f"{principal}/role-assignments/{{assignment_id}}", "DELETE"): policy,
        (f"{principal}/domain-memberships/{{domain_id:path}}", "PUT"): policy,
        (f"{principal}/domain-memberships/{{domain_id:path}}", "DELETE"): policy,
        (f"{principal}/grants/{{grant_id}}", "PUT"): policy,
        (f"{principal}/grants/{{grant_id}}", "DELETE"): policy,
        (f"{principal}/revocation", "POST"): revocation,
        (f"{principal}/revocation", "GET"): revocation,
        (f"{principal}/revocation", "DELETE"): revocation,
    }


def test_connector_admin_routes_declare_config_manage() -> None:
    """PRP-42: every connector admin route needs config.manage (customer-level in the route)."""
    app = create_app(Settings(env="local"))
    base = "/api/v1/admin/sources/connectors"
    found = {
        (e.path, m): e.permissions
        for e in route_inventory(app)
        if e.path.startswith(base)
        for m in e.methods
    }
    config = ("config.manage",)
    item = f"{base}/{{config_id}}"
    assert found == {
        (base, "POST"): config,
        (base, "GET"): config,
        (item, "GET"): config,
        (item, "PUT"): config,
        (item, "DELETE"): config,
        (f"{item}/enable", "POST"): config,
        (f"{item}/disable", "POST"): config,
        (f"{item}/worker-access", "GET"): config,
        (f"{item}/worker-access", "POST"): config,
        (f"{item}/worker-access", "DELETE"): config,
    }


def test_producer_admin_routes_declare_config_manage() -> None:
    """PRP-41: every producer admin route needs config.manage (customer-level on top)."""
    app = create_app(Settings(env="local"))
    base = "/api/v1/admin/sources/producers"
    found = {
        (e.path, m): e.permissions
        for e in route_inventory(app)
        if e.path.startswith(base)
        for m in e.methods
    }
    perm = ("config.manage",)
    one = f"{base}/{{producer_id}}"
    assert found == {
        (base, "POST"): perm,
        (base, "GET"): perm,
        (one, "GET"): perm,
        (f"{one}/rotate", "POST"): perm,
        (f"{one}/disable", "POST"): perm,
        (f"{one}/enable", "POST"): perm,
    }


def test_audit_search_export_routes_declare_their_permissions() -> None:
    """PRP-40: search, denials and SIEM status need audit.read; export needs audit.export."""
    app = create_app(Settings(env="local"))
    found = {
        (e.path, m): e.permissions
        for e in route_inventory(app)
        if e.path.startswith("/api/v1/audit/")
        and e.path.split("/")[4] in {"search", "export", "denials", "siem"}
        for m in e.methods
    }
    assert found == {
        ("/api/v1/audit/search", "GET"): ("audit.read",),
        ("/api/v1/audit/export", "GET"): ("audit.export",),
        ("/api/v1/audit/denials", "GET"): ("audit.read",),
        ("/api/v1/audit/siem/status", "GET"): ("audit.read",),
    }


def test_platform_admin_routes_declare_config_manage() -> None:
    """PRP-44: every platform admin route needs config.manage (customer-level on top)."""
    app = create_app(Settings(env="local"))
    base = "/api/v1/admin/platform"
    found = {
        (e.path, m): e.permissions
        for e in route_inventory(app)
        if e.path.startswith(base)
        for m in e.methods
    }
    perm = ("config.manage",)
    domain = f"{base}/domains/{{domain_id}}"
    budget = f"{base}/budgets/{{budget_id}}"
    sheet = f"{base}/price-sheets/{{snapshot_id}}"
    assert found == {
        (f"{base}/domains", "POST"): perm,
        (f"{base}/domains", "GET"): perm,
        (domain, "GET"): perm,
        (f"{domain}/retire", "POST"): perm,
        (f"{base}/budgets", "POST"): perm,
        (f"{base}/budgets", "GET"): perm,
        (budget, "GET"): perm,
        (budget, "PUT"): perm,
        (budget, "DELETE"): perm,
        (f"{base}/price-sheets", "POST"): perm,
        (f"{base}/price-sheets", "GET"): perm,
        (sheet, "GET"): perm,
        (f"{sheet}/coverage", "GET"): perm,
        (f"{base}/review-policy", "GET"): perm,
        (f"{base}/review-policy", "PUT"): perm,
        # PRP-83: the read-only residency report.
        (f"{base}/residency", "GET"): perm,
    }


def test_system_admin_routes_declare_config_manage() -> None:
    """PRP-45: every system admin route needs config.manage (deployment-scoped on top)."""
    app = create_app(Settings(env="local"))
    base = "/api/v1/admin/system"
    found = {
        (e.path, m): e.permissions
        for e in route_inventory(app)
        if e.path.startswith(base)
        for m in e.methods
    }
    perm = ("config.manage",)
    assert found == {
        (f"{base}/status", "GET"): perm,
        (f"{base}/checklist", "GET"): perm,
        (f"{base}/settings", "GET"): perm,
        (f"{base}/settings/{{key}}", "GET"): perm,
        (f"{base}/settings/{{key}}", "PUT"): perm,
    }


def test_role_gated_routes_are_exactly_the_declared_set() -> None:
    """PRP-48 item 1 (#91): the workspace route is role-gated and claims no permission."""
    from neurosphere_api.authz import ROLE_GATED_PATHS

    app = create_app(Settings(env="local"))
    gated = {(e.path, e.methods, e.permissions) for e in route_inventory(app) if e.role_gated}
    assert gated == {("/api/v1/workspaces/{role}", ("GET",), ())}
    assert ROLE_GATED_PATHS == {"/api/v1/workspaces/{role}"}
    assert not ROLE_GATED_PATHS & PUBLIC_PATHS


def test_role_gated_path_without_the_role_marker_is_flagged() -> None:
    """PRP-48 item 1: the path alone is not enough; the route must carry ``require_role``."""
    router = APIRouter()

    @router.get("/{role}")
    async def unguarded(role: str) -> dict[str, str]:
        return {}

    app = FastAPI(openapi_url=None)
    app.include_router(router, prefix="/api/v1/workspaces")
    flagged = undeclared_routes(app, public_paths=frozenset())
    assert [(e.path, e.role_gated) for e in flagged] == [("/api/v1/workspaces/{role}", False)]


def test_identity_role_mapping_view_declares_policy_manage() -> None:
    """PRP-138 item 5: the effective role mapping is a GET-only policy.manage read."""
    app = create_app(Settings(env="local"))
    path = "/api/v1/admin/identity/role-mapping"
    found = {
        (e.path, m): e.permissions
        for e in route_inventory(app)
        if e.path == path
        for m in e.methods
    }
    assert found == {(path, "GET"): ("policy.manage",)}


def test_authenticated_self_routes_are_exactly_the_declared_set() -> None:
    """PRP-138 item 5: ``/api/v1/me/access`` is the only authenticated-self route, GET only."""
    from neurosphere_api.authz import AUTHENTICATED_SELF_PATHS

    app = create_app(Settings(env="local"))
    found = {
        (e.path, e.methods, e.permissions) for e in route_inventory(app) if e.authenticated_self
    }
    assert found == {("/api/v1/me/access", ("GET",), ())}
    assert AUTHENTICATED_SELF_PATHS == {"/api/v1/me/access"}
    assert all(e.compliant for e in route_inventory(app) if e.authenticated_self)


def test_source_status_routes_declare_their_permissions() -> None:
    """PRP-139 item 3: reading needs data.read anywhere; the admin view needs config.manage."""
    app = create_app(Settings(env="local"))
    found = {
        (e.path, m): e.permissions
        for e in route_inventory(app)
        if e.path in ("/api/v1/sources/status", "/api/v1/admin/sources/status")
        for m in e.methods
    }
    assert found == {
        ("/api/v1/sources/status", "GET"): ("data.read",),
        ("/api/v1/admin/sources/status", "GET"): ("config.manage",),
    }


def test_estate_coverage_route_declares_config_manage() -> None:
    """PRP-117 item 4: the coverage route needs config.manage (customer-level on top)."""
    app = create_app(Settings(env="local"))
    path = "/api/v1/admin/sources/coverage"
    found = {
        (e.path, m): e.permissions
        for e in route_inventory(app)
        if e.path.startswith(path)
        for m in e.methods
    }
    assert found == {(path, "GET"): ("config.manage",)}


def test_agent_identity_routes_declare_their_permissions() -> None:
    """PRP-137 item 5: writing an alias needs catalog.curate, reading needs data.read."""
    app = create_app(Settings(env="local"))
    path = "/api/v1/agent-identity/domains/{domain}/aliases"
    found = {
        (e.path, m): e.permissions
        for e in route_inventory(app)
        if e.path == path
        for m in e.methods
    }
    assert found == {(path, "PUT"): ("catalog.curate",), (path, "GET"): ("data.read",)}


def test_notification_admin_routes_declare_customer_level_config_manage() -> None:
    """PRP-107 item 7: every notification admin route needs deployment-scoped config.manage."""
    app = create_app(Settings(env="local"))
    base = "/api/v1/admin/notifications"
    found = {
        (e.path, m): e.permissions
        for e in route_inventory(app)
        if e.path.startswith(base)
        for m in e.methods
    }
    perm = ("config.manage",)
    expected = {
        (f"{base}/channel-kinds", "GET"),
        (f"{base}/channels", "GET"),
        (f"{base}/channels", "POST"),
        (f"{base}/channels/{{channel_id}}", "GET"),
        (f"{base}/channels/{{channel_id}}", "PUT"),
        (f"{base}/channels/{{channel_id}}", "DELETE"),
        (f"{base}/channels/{{channel_id}}/test", "POST"),
        (f"{base}/subscriptions", "GET"),
        (f"{base}/subscriptions", "POST"),
        (f"{base}/subscriptions/{{subscription_id}}", "GET"),
        (f"{base}/subscriptions/{{subscription_id}}", "PUT"),
        (f"{base}/subscriptions/{{subscription_id}}", "DELETE"),
        (f"{base}/deliveries", "GET"),
    }
    assert set(found) == expected
    assert set(found.values()) == {perm}


def test_capture_admin_routes_are_read_only_config_manage() -> None:
    """PRP-103 item 5: the three capture admin routes are GET-only and need config.manage."""
    app = create_app(Settings(env="local"))
    base = "/api/v1/admin/interactions"
    found = {
        (e.path, m): e.permissions
        for e in route_inventory(app)
        if e.path.startswith(base)
        for m in e.methods
    }
    perm = ("config.manage",)
    assert found == {
        (f"{base}/capture-policies", "GET"): perm,
        (f"{base}/capture-policies/{{policy_id}}", "GET"): perm,
        (f"{base}/capture-status", "GET"): perm,
    }
