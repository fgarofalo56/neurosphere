"""PRP-93: the MCP server and the realtime gateway take OIDC tokens through the one validator."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx
import pytest
from authz.authz_helpers import FakeClock  # pyright: ignore[reportMissingImports]
from neurosphere_api.mcp.server import (
    MCP_PATH,
    PROTECTED_RESOURCE_METADATA_PATH,
    create_mcp_server,
)
from neurosphere_api.mcp.server.stdio import check_stdio_allowed
from neurosphere_api.realtime import RealtimeSettings, configure_realtime
from neurosphere_api.realtime.router import PREFIX
from neurosphere_api.runtime.builders import AUTHENTICATOR, BuildContext
from neurosphere_core.aggregates import InMemoryAggregateStore
from neurosphere_core.auth.oidc import OidcValidator
from neurosphere_core.cloud import Settings
from neurosphere_core.errors import InvalidSchemaError
from runtime_api.runtime_helpers import (  # pyright: ignore[reportMissingImports]
    Composed,
    compose,
)
from runtime_planes.planes_helpers import (  # pyright: ignore[reportMissingImports]
    MCP_ENV,
    DataFakes,
    builders,
    cs,
    plane_backends,
    stub_data_builder,
)
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from .oidc_app import (
    INJECTIONS,
    ISSUER,
    KNOWN,
    UNKNOWN,
    compose_oidc,
    oidc_env,
    overrides,
    provider,
    token,
)

WS_URL = f"{PREFIX}/ws"
CLIENT_MODE = {
    "NS_AUTH_OIDC_AUDIENCE_MODE": "client_id",
    "NS_AUTH_OIDC_AUDIENCES": None,
    "NS_AUTH_OIDC_CLIENT_ID_CLAIM": "client_id",
    "NS_AUTH_OIDC_CLIENT_IDS": "web-client",
}


def _compose_mcp(probe: Any = None) -> Composed:
    clock = FakeClock()
    chain = builders(stub_data_builder(DataFakes()), probe=probe)
    return compose(overrides(clock, backends=plane_backends()), builders=chain, clock=clock)


def _mcp_env(monkeypatch: pytest.MonkeyPatch, **changes: str | None) -> None:
    oidc_env(monkeypatch, **{**MCP_ENV, **changes})


def _mcp_token(composed: Composed, subject: str = KNOWN, **claims: Any) -> str:
    return token(
        composed.clock, subject, **{"aud": cs.MCP_AUDIENCE, "scope": "openid mcp.invoke", **claims}
    )


@asynccontextmanager
async def _client(composed: Composed) -> AsyncIterator[httpx.AsyncClient]:
    app = composed.app
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url=f"https://{cs.MCP_HOST}"
        ) as client,
    ):
        yield client


# -- MCP ---------------------------------------------------------------------------------------


async def test_mcp_accepts_an_oidc_token_within_the_policy_scope(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _mcp_env(monkeypatch)
    seen: list[Any] = []

    def probe(ctx: BuildContext) -> None:
        seen.append(ctx.shared(AUTHENTICATOR))

    composed = _compose_mcp(probe)
    assert composed.registry.get("mcp_server").state == "ok", composed.registry.get("mcp_server")
    # One validator class over one issuer configuration; only the audience differs.
    rest, mcp = seen[0], composed.app.state.mcp_server.validator
    assert type(rest) is type(mcp) is OidcValidator
    assert mcp.config == rest.config.for_audiences((cs.MCP_AUDIENCE,))
    with provider():
        async with _client(composed) as client:
            listed = await cs.rpc(client, "tools/list", token=_mcp_token(composed))
            found = await cs.call_tool(
                client, _mcp_token(composed), "search_catalog", cs.query_args("agent")
            )
    assert listed.status_code == 200, listed.text
    assert {r["data"].get("domain_id") for r in cs.records(found)} == {cs.FINANCE}


async def test_mcp_metadata_names_the_oidc_issuer(monkeypatch: pytest.MonkeyPatch) -> None:
    _mcp_env(monkeypatch)
    composed = _compose_mcp()
    async with _client(composed) as client:
        metadata = await client.get(PROTECTED_RESOURCE_METADATA_PATH)
    assert metadata.json()["authorization_servers"] == [ISSUER]


@pytest.mark.parametrize(
    ("claims", "status"),
    [
        ({"aud": "neurosphere-api"}, 401),
        ({"iss": f"{ISSUER}/"}, 401),
        ({"exp": 1}, 401),
        ({"sub": None}, 401),
        ({"kid": "rotated-away"}, 401),
        ({"scope": "openid"}, 403),
    ],
    ids=["rest_audience", "wrong_issuer", "expired", "no_subject", "unknown_key", "no_scope"],
)
async def test_mcp_refuses(
    monkeypatch: pytest.MonkeyPatch, claims: dict[str, Any], status: int
) -> None:
    _mcp_env(monkeypatch)
    composed = _compose_mcp()
    with provider():
        async with _client(composed) as client:
            response = await cs.rpc(client, "tools/list", token=_mcp_token(composed, **claims))
    assert response.status_code == status, response.text


async def test_an_mcp_token_is_refused_by_the_rest_api(monkeypatch: pytest.MonkeyPatch) -> None:
    _mcp_env(monkeypatch)
    composed = _compose_mcp()
    with provider():
        async with _client(composed) as client:
            response = await client.get(
                "/api/v1/me/domains", headers=cs.bearer(_mcp_token(composed))
            )
    assert response.status_code == 401


@pytest.mark.parametrize("shape", sorted(INJECTIONS))
async def test_mcp_ignores_injected_roles(monkeypatch: pytest.MonkeyPatch, shape: str) -> None:
    env, injected = INJECTIONS[shape]
    _mcp_env(monkeypatch, **env)
    composed = _compose_mcp()
    args = cs.query_args("agent")
    with provider():
        async with _client(composed) as client:
            nobody = await cs.call_tool(
                client, _mcp_token(composed, UNKNOWN, **injected), "search_catalog", args
            )
            analyst = await cs.call_tool(
                client, _mcp_token(composed, **injected), "search_catalog", args
            )
    assert nobody["isError"] is True
    assert {r["data"].get("domain_id") for r in cs.records(analyst)} == {cs.FINANCE}


@pytest.mark.parametrize(
    "changes",
    [
        {"NS_AUTH_OIDC_ISSUER": None},
        {"NS_AUTH_OIDC_JWKS_URI": None},
        {"NS_AUTH_OIDC_AUDIENCES": None},
        {"NS_AUTH_OIDC_TENANT_LABEL": None},
        {"NS_AUTH_OIDC_SUBJECT_CLAIM": None},
        {"NS_MCP_AUDIENCES": '["neurosphere-api"]'},
        {**CLIENT_MODE, "NS_MCP_AUDIENCES": '["web-client"]'},
    ],
    ids=[
        "no_issuer",
        "no_jwks",
        "no_audience",
        "no_tenant",
        "no_subject",
        "rest_audience",
        "rest_client",
    ],
)
def test_mcp_is_not_mounted(monkeypatch: pytest.MonkeyPatch, changes: dict[str, Any]) -> None:
    _mcp_env(monkeypatch, **changes)
    composed = _compose_mcp()
    assert composed.registry.get("mcp_server").state == "failed"
    assert not [r for r in composed.app.router.routes if getattr(r, "path", None) == MCP_PATH]


async def test_mcp_in_client_id_mode_has_its_own_clients(monkeypatch: pytest.MonkeyPatch) -> None:
    _mcp_env(monkeypatch, **CLIENT_MODE, NS_MCP_AUDIENCES='["mcp-client"]')
    composed = _compose_mcp()
    own = _mcp_token(composed, aud=None, client_id="mcp-client")
    rest = _mcp_token(composed, aud=None, client_id="web-client")
    with provider():
        async with _client(composed) as client:
            assert (await cs.rpc(client, "tools/list", token=own)).status_code == 200
            assert (await cs.rpc(client, "tools/list", token=rest)).status_code == 401


def test_mcp_refuses_a_validator_of_the_other_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    _mcp_env(monkeypatch)
    composed = _compose_mcp()
    entra = cs.make_mcp_validator(composed.clock)
    with pytest.raises(InvalidSchemaError):
        create_mcp_server(composed.app, cs.mcp_settings(), validator=entra)


def test_stdio_mcp_still_needs_the_dev_issuer(monkeypatch: pytest.MonkeyPatch) -> None:
    _mcp_env(monkeypatch)
    mount = _compose_mcp().app.state.mcp_server
    with pytest.raises(InvalidSchemaError) as info:
        check_stdio_allowed(Settings(env="local"), mount)
    assert info.value.reason == "stdio_refused"


# -- realtime ----------------------------------------------------------------------------------


def _realtime(monkeypatch: pytest.MonkeyPatch, **env: str) -> tuple[Any, Any]:
    oidc_env(monkeypatch, **env)
    app = compose_oidc()
    registry = configure_realtime(
        app.composed.app,
        aggregate_reader=InMemoryAggregateStore(),
        settings=RealtimeSettings(),
        clock=app.clock,
    )
    return app, registry


def _until_pong(ws: Any) -> None:
    ws.send_json({"type": "ping"})
    for _ in range(20):
        if ws.receive_json()["type"] == "pong":
            return
    raise AssertionError("no pong")


def _subscribe(client: TestClient, raw: str, domain_id: str) -> dict[str, Any]:
    with client.websocket_connect(WS_URL, subprotocols=["ns.bearer", raw]) as ws:
        ws.send_json({"type": "subscribe", "domain_id": domain_id})
        for _ in range(20):
            message = ws.receive_json()
            if message["type"] in ("subscribed", "error"):
                return message
    raise AssertionError("no answer")


def test_realtime_accepts_an_oidc_token(monkeypatch: pytest.MonkeyPatch) -> None:
    app, _ = _realtime(monkeypatch)
    raw = token(app.clock)
    with provider(), app.composed.client() as client:
        with client.websocket_connect(WS_URL, subprotocols=["ns.bearer", raw]) as ws:
            assert ws.accepted_subprotocol == "ns.bearer"
            _until_pong(ws)


@pytest.mark.parametrize("claims", [{"iss": "https://x.test"}, {"aud": "account"}, {"exp": 1}])
def test_realtime_refuses_with_4401(monkeypatch: pytest.MonkeyPatch, claims: Any) -> None:
    app, registry = _realtime(monkeypatch)
    raw = token(app.clock, **claims)
    with provider(), app.composed.client() as client:
        with (
            client.websocket_connect(WS_URL, subprotocols=["ns.bearer", raw]) as ws,
            pytest.raises(WebSocketDisconnect) as info,
        ):
            ws.receive_json()
    assert info.value.code == 4401
    assert registry.session_count == 0


@pytest.mark.parametrize("shape", sorted(INJECTIONS))
def test_realtime_ignores_injected_roles(monkeypatch: pytest.MonkeyPatch, shape: str) -> None:
    env, injected = INJECTIONS[shape]
    app, _ = _realtime(monkeypatch, **env)
    with provider(), app.composed.client() as client:
        for subject, domain_id in ((UNKNOWN, cs.FINANCE), (KNOWN, cs.OPERATIONS)):
            plain = _subscribe(client, token(app.clock, subject), domain_id)
            forged = _subscribe(client, token(app.clock, subject, **injected), domain_id)
            assert forged["type"] == plain["type"] == "error"
