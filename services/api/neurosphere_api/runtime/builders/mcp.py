"""MCP server builder (PRP-29 item 8), following the mount contract of ``mcp/server/__init__.py``.

``mcp_server`` is OPTIONAL:

* ``NS_MCP_RESOURCE_SERVER_URL`` unset: ``disabled``. No ``/mcp`` route exists and the RFC 9728
  metadata route keeps answering 503 ``mcp_unconfigured``.
* Set: ``load_mcp_server_settings`` (invalid -> ``failed("mcp_settings_invalid")``), then an MCP
  ``JwtValidator`` from ``mcp_jwt_config`` (the deployment's cloud and ``NS_AUTH_TENANT_ID``, the
  MCP audiences ONLY, the Entra JWKS over ``httpx``), then, because the authz builder already ran
  ``configure_authz``, ``create_mcp_server(app, settings, validator=..., rest_audiences=
  NS_AUTH_AUDIENCES)``. The factory refuses MCP audiences that overlap the REST ones and a
  cloud/tenant binding that differs from REST authz (``failed("mcp_config_invalid")``). Finally
  the exact-path ``Route("/mcp")`` is appended to ``app.router.routes`` and the existing app
  lifespan runs the SDK session manager.

``NS_AUTH_PROVIDER=oidc`` (PRP-93): the validator is the REST API's ``OidcValidator`` class over
the same issuer configuration, bound to the MCP audiences (client ids in ``client_id`` mode). An
incomplete ``NS_AUTH_OIDC_*`` leaves ``authz``, and with it this component, unavailable.

Stored setting (PRP-45): a ``mcp_server`` setting in the startup snapshot replaces the
``NS_MCP_RESOURCE_SERVER_URL`` decision (its endpoint is the resource URL; ``enabled false`` is
``disabled``). Restart to apply.

The route is appended only here, at composition time: ``create_app`` (and so the exported
``openapi.json``) never has it, and a Starlette ``Route`` is not an OpenAPI operation anyway.
MCP tools reach the PRP-17 action plane through ``app.state`` (``StatePorts.action_plane``),
i.e. the ONE ``ACTION_SERVICE`` the planes builder published; this builder requires it.

Test code may hand a prebuilt MCP ``JwtValidator`` through ``ctx.overrides.backend(
"mcp_validator")`` (it must still accept exactly the MCP audiences); ``main.create`` never does.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Final

import httpx
from neurosphere_core.admin.runtime import mcp_server_init_args
from neurosphere_core.auth.jwt import JwtValidator, create_jwt_validator
from neurosphere_core.auth.jwt.config import normalize_tenant_id
from neurosphere_core.auth.jwt.jwks import DEFAULT_FETCH_TIMEOUT_SECONDS
from neurosphere_core.auth.oidc import OidcValidator, create_oidc_validator, load_oidc_config
from neurosphere_core.errors import InvalidSchemaError
from pydantic import ValidationError

from neurosphere_api.admin.system.stored import STORED_SETTINGS
from neurosphere_api.mcp.server import (
    McpServerSettings,
    create_mcp_server,
    load_mcp_server_settings,
    mcp_jwt_config,
)
from neurosphere_api.runtime.builders import (
    ACTION_SERVICE,
    AUTH_SETTINGS,
    AUTHENTICATOR,
    BuildContext,
    BuilderSpec,
    ComponentUnavailableError,
)
from neurosphere_api.runtime.settings import AuthSettings

__all__ = ["BUILDER", "COMPONENTS", "build"]

COMPONENTS: Final = ("mcp_server",)


class _HttpxCloser:
    """Adapts ``httpx.AsyncClient.aclose`` to the ``ClientLifetime`` ``close`` contract."""

    def __init__(self, client: httpx.AsyncClient) -> None:
        self._client = client

    async def close(self) -> None:
        await self._client.aclose()


def _validator(ctx: BuildContext, settings: McpServerSettings, tenant_id: str) -> JwtValidator:
    override = ctx.overrides.backend("mcp_validator")
    if override is not None:
        if not isinstance(override, JwtValidator):
            raise ComponentUnavailableError("mcp_validator_invalid")
        return override
    try:
        config = mcp_jwt_config(ctx.settings, settings, tenant_id=tenant_id)
    except InvalidSchemaError:
        raise ComponentUnavailableError("mcp_config_invalid") from None
    client = httpx.AsyncClient(timeout=DEFAULT_FETCH_TIMEOUT_SECONDS, follow_redirects=False)
    ctx.lifetime.register(_HttpxCloser(client))
    clock = ctx.overrides.clock
    if clock is None:
        return create_jwt_validator(config, client)
    return create_jwt_validator(config, client, clock=clock)


def _oidc_validator(ctx: BuildContext, settings: McpServerSettings) -> OidcValidator:
    try:
        config = load_oidc_config(ctx.settings).for_audiences(settings.effective_audiences)
    except InvalidSchemaError:
        raise ComponentUnavailableError("mcp_config_invalid") from None
    client = httpx.AsyncClient(timeout=DEFAULT_FETCH_TIMEOUT_SECONDS, follow_redirects=False)
    ctx.lifetime.register(_HttpxCloser(client))
    clock = ctx.overrides.clock
    if clock is None:
        return create_oidc_validator(config, client)
    return create_oidc_validator(config, client, clock=clock)


def _entra_validator(
    ctx: BuildContext, settings: McpServerSettings, auth: AuthSettings
) -> JwtValidator:
    if auth.tenant_id is None:
        raise ComponentUnavailableError("tenant_id_missing")
    try:
        tenant_id = normalize_tenant_id(auth.tenant_id)
    except ValueError:
        raise ComponentUnavailableError("tenant_id_invalid") from None
    return _validator(ctx, settings, tenant_id)


def _date_clock(ctx: BuildContext) -> Callable[[], datetime] | None:
    clock = ctx.overrides.clock
    if clock is None:
        return None
    return lambda: datetime.fromtimestamp(clock(), UTC)


def _mount(ctx: BuildContext, settings: McpServerSettings) -> None:
    # Mount contract step 3: only after configure_authz succeeded (AUTHENTICATOR is published
    # by the authz builder right after it).
    ctx.shared(AUTHENTICATOR)
    auth = ctx.shared(AUTH_SETTINGS)
    ctx.shared(ACTION_SERVICE)  # MCP tools share the ONE composed executor
    validator: JwtValidator | OidcValidator
    if auth.provider == "oidc":
        validator = _oidc_validator(ctx, settings)
    else:
        validator = _entra_validator(ctx, settings, auth)
    try:
        mount = create_mcp_server(
            ctx.app,
            settings,
            validator=validator,
            clock=_date_clock(ctx),
            rest_audiences=auth.audiences,
        )
    except InvalidSchemaError:
        raise ComponentUnavailableError("mcp_config_invalid") from None
    ctx.app.router.routes.append(mount.route())


def _stored_settings(ctx: BuildContext) -> tuple[bool, McpServerSettings | None]:
    """``(applies, settings)`` from the stored ``mcp_server`` setting (PRP-45): the stored
    endpoint is the resource URL (init argument, beats ``NS_MCP_RESOURCE_SERVER_URL``);
    audiences, scope and hosts stay env; ``enabled false`` disables the server."""
    snapshot = ctx.maybe_shared(STORED_SETTINGS)
    stored = None if snapshot is None else snapshot.setting("mcp_server")
    if stored is None:
        return False, None
    args = mcp_server_init_args(stored)
    if args is None:
        return True, None
    try:
        return True, McpServerSettings(**args)
    except ValidationError:
        raise InvalidSchemaError("invalid stored MCP server setting", reason="config") from None


def build(ctx: BuildContext) -> None:
    try:
        applies, settings = _stored_settings(ctx)
        if not applies:
            settings = load_mcp_server_settings()
    except InvalidSchemaError:
        ctx.failed("mcp_server", "mcp_settings_invalid")
        return
    if settings is None:
        ctx.disabled("mcp_server")
        return
    ctx.attempt("mcp_server", lambda: _mount(ctx, settings))


BUILDER: Final = BuilderSpec("mcp", COMPONENTS, build)
