"""MCP admin API: the ADR-0009 private-network override routes (PRP-69 item 4).

* ``PUT`` and ``DELETE /api/v1/mcp/admin/servers/{server_id}/private-network`` need the
  deployment-scoped ``config.manage`` (PRP-48), checked before any lookup (the 401/403 and
  "identical 403 for known and unknown ids" cases run in ``test_admin.py`` over every route);
* ``If-Match`` is required and honoured like ``PATCH /servers/{server_id}``;
* with the deployment switch off, setting is refused (``private_network_disabled``), a stored
  override is shown but inactive, and clearing still works;
* every set and clear is audited, refusals included, with the server id, the requested host and
  CIDRs and nothing else (no URL, no resolved address).

In-process only: the external server is an SDK ``MCPServer`` behind an ASGI transport and DNS is
a stub.
"""

from __future__ import annotations

import os
import re
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from typing import Any

import client_fixtures  # pyright: ignore[reportMissingImports]
import httpx
import pytest
from admin_fixtures import (  # pyright: ignore[reportMissingImports]
    AUDIT_CHAIN,
    DOMAIN_ADMIN,
    PREFIX,
    SERVER_URL,
    SERVER_URL_2,
    AdminEnv,
    people,
)
from authz import authz_helpers as helpers  # pyright: ignore[reportMissingImports]
from neurosphere_api.mcp.admin import McpAdminPlane, configure_mcp_admin
from neurosphere_contracts.audit.v1.audit_record import AuditRecord
from neurosphere_core.audit import AuditRepository, InMemoryAuditStore
from neurosphere_core.audit.canonical import sha256_digest
from neurosphere_core.cloud import CloudName
from neurosphere_core.mcp import McpClientPolicy, McpRegistry

HOST = "mcp.example.com"
CIDRS = ["10.1.0.0/16", "fd12:3456:789a::/48"]
ON = McpClientPolicy(cloud=CloudName.COMMERCIAL, private_network_enabled=True)
OFF = McpClientPolicy(cloud=CloudName.COMMERCIAL)
SET_OP = "mcp.server.private_network.set"
CLEAR_OP = "mcp.server.private_network.clear"
_URL_RE = re.compile(r"https?://|/mcp\b")


@asynccontextmanager
async def private_env(
    policy: McpClientPolicy, answers: dict[str, Sequence[Sequence[str]]] | None = None
) -> AsyncIterator[AdminEnv]:
    """``admin_fixtures.admin_env`` with an explicit client policy (the deployment switch)."""
    auth = helpers.harness(*people(), routers={})
    audit = AuditRepository(InMemoryAuditStore())
    resolved = answers if answers is not None else {HOST: [["10.1.2.3"]]}
    async with client_fixtures.harness(policy=policy, answers=resolved) as external:
        configure_mcp_admin(
            auth.app,
            McpAdminPlane(registry=external.registry, client=external.client, audit=audit),
        )
        transport = httpx.ASGITransport(app=auth.app, raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as http:
            yield AdminEnv(auth=auth, external=external, audit=audit, http=http)


async def _etag(env: AdminEnv, server_id: str) -> str:
    response = await env.server(server_id)
    assert response.status_code == 200, response.text
    return response.headers["ETag"]


async def _put(
    env: AdminEnv,
    server_id: str,
    *,
    host: str = HOST,
    cidrs: list[str] | None = None,
    if_match: str | None = None,
    who: str | None = None,
) -> httpx.Response:
    etag = if_match if if_match is not None else await _etag(env, server_id)
    headers = env.headers(**{"If-Match": etag}) if who is None else env.headers(who)
    if who is not None:
        headers["If-Match"] = etag
    return await env.http.put(
        f"{PREFIX}/servers/{server_id}/private-network",
        json={"host": host, "cidrs": CIDRS if cidrs is None else cidrs},
        headers=headers,
    )


async def _delete(env: AdminEnv, server_id: str, *, if_match: str | None = None) -> httpx.Response:
    etag = if_match if if_match is not None else await _etag(env, server_id)
    return await env.http.delete(
        f"{PREFIX}/servers/{server_id}/private-network",
        headers=env.headers(**{"If-Match": etag}),
    )


async def _records(env: AdminEnv, operation: str) -> list[AuditRecord]:
    records = await env.audit.read_range(AUDIT_CHAIN, limit=200)
    return [r for r in records if r.operation == operation]


def _after_detail(records: list[AuditRecord]) -> tuple[str, str]:
    after = [r for r in records if r.kind == "after"]
    assert len(after) == 1
    outcome = after[0].outcome
    assert outcome is not None and outcome.detail is not None
    return outcome.result, outcome.detail


# -- switch on ------------------------------------------------------------------------------------


async def test_set_returns_the_override_and_a_new_etag() -> None:
    async with private_env(ON) as env:
        server = await env.register()
        assert server["private_network"] is None
        assert (server["private_network_enabled"], server["private_network_active"]) == (
            True,
            False,
        )
        before = await _etag(env, server["id"])
        response = await _put(env, server["id"], host="MCP.Example.com.")
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["private_network"]["host"] == HOST
        assert body["private_network"]["cidrs"] == CIDRS
        assert body["private_network"]["set_by"]
        assert body["private_network_active"] is True
        assert response.headers["ETag"] != before
        reread = (await env.server(server["id"])).json()
        assert reread["private_network"] == body["private_network"]


async def test_set_and_clear_are_audited_with_host_and_cidrs_only() -> None:
    async with private_env(ON) as env:
        server = await env.register()
        assert (await _put(env, server["id"])).status_code == 200
        assert (await _delete(env, server["id"])).status_code == 200
        set_records = await _records(env, SET_OP)
        clear_records = await _records(env, CLEAR_OP)
    assert [r.kind for r in set_records] == ["before", "after"]
    assert [r.kind for r in clear_records] == ["before", "after"]
    result, detail = _after_detail(set_records)
    assert result == "succeeded"
    assert detail == f"private_network_set:host={HOST}:cidrs=2"
    # The exact host and CIDR list are bound by digest (the content guard allows no free text).
    expected = sha256_digest({"host": HOST, "cidrs": CIDRS})
    assert {r.subject.target_version for r in set_records if r.subject} == {expected}
    assert _after_detail(clear_records) == ("succeeded", "private_network_cleared")
    for record in set_records + clear_records:
        assert record.channel == "rest"
        assert record.subject is not None
        assert record.subject.target.entity_type == "mcp_server"
        assert record.subject.target.canonical_id.endswith(f":mcp:server:{server['id']}")
        dumped = record.model_dump_json()
        assert not _URL_RE.search(dumped)
        assert not re.search(r"10\.1\.2\.3", dumped)  # never a resolved address


async def test_clear_returns_an_empty_override() -> None:
    async with private_env(ON) as env:
        server = await env.register()
        await _put(env, server["id"])
        response = await _delete(env, server["id"])
        assert response.status_code == 200, response.text
        assert response.json()["private_network"] is None
        assert response.json()["private_network_active"] is False


@pytest.mark.parametrize(
    ("cidrs", "status", "reason"),
    [
        (["0.0.0.0/0"], 403, "private_network_cidr_refused"),
        (["100.64.0.0/10"], 403, "private_network_cidr_refused"),
        (["169.254.169.254/32"], 403, "private_network_cidr_refused"),
        (["fd00:ec2::/48"], 403, "private_network_cidr_refused"),
        (["10.0.0.1/8"], 422, "invalid_private_network_override"),
        ([f"10.{i}.0.0/16" for i in range(9)], 422, "invalid_private_network_override"),
        (["fd12:3456:789a::%1/48"], 422, "invalid_private_network_override"),  # zone id
    ],
)
async def test_refused_cidrs_are_audited(cidrs: list[str], status: int, reason: str) -> None:
    async with private_env(ON) as env:
        server = await env.register()
        response = await _put(env, server["id"], cidrs=cidrs)
        assert response.status_code == status, response.text
        assert response.json()["reason"] == reason
        records = await _records(env, SET_OP)
        assert (await env.server(server["id"])).json()["private_network"] is None
    result, detail = _after_detail(records)
    assert result == "failed"
    assert detail == f"{reason}:host={HOST}:cidrs={len(cidrs)}"
    expected = sha256_digest({"host": HOST, "cidrs": cidrs})
    assert {r.subject.target_version for r in records if r.subject} == {expected}


@pytest.mark.parametrize("host", ["other.example.com", "example.com", "10.1.2.3"])
async def test_a_host_other_than_the_server_host_is_refused(host: str) -> None:
    async with private_env(ON) as env:
        server = await env.register()
        response = await _put(env, server["id"], host=host)
        assert response.status_code == 422, response.text
        assert response.json()["reason"] == "invalid_private_network_override"


async def test_if_match_is_required_and_honoured() -> None:
    async with private_env(ON) as env:
        server = await env.register()
        missing = await env.http.put(
            f"{PREFIX}/servers/{server['id']}/private-network",
            json={"host": HOST, "cidrs": CIDRS},
            headers=env.headers(),
        )
        assert missing.status_code == 422
        stale = await _put(env, server["id"], if_match='"999"')
        assert stale.status_code == 409, stale.text
        assert stale.json()["reason"] == "server_modified"
        stale_clear = await _delete(env, server["id"], if_match='"999"')
        assert stale_clear.status_code == 409
        failed = [r for r in await _records(env, SET_OP) if r.kind == "after"]
        assert failed[-1].outcome is not None and failed[-1].outcome.result == "failed"


async def test_an_unknown_server_is_refused_for_an_admin_and_audited() -> None:
    async with private_env(ON) as env:
        unknown = "mcp-" + "b" * 32
        response = await _put(env, unknown, if_match='"1"')
        assert response.status_code == 403
        assert response.json()["reason"] == "mcp_server_not_registered"
        records = await _records(env, SET_OP)
    assert _after_detail(records)[0] == "failed"


async def test_an_override_on_one_server_never_appears_on_another() -> None:
    async with private_env(ON) as env:
        first = await env.register()
        second = await env.register(SERVER_URL_2, name="Other")
        await _put(env, first["id"])
        other = (await env.server(second["id"])).json()
        assert other["private_network"] is None
        # The other server's own override must name its own host.
        response = await _put(env, second["id"], host=HOST)
        assert response.status_code == 422


async def test_an_ordinary_domain_admin_is_refused_before_any_lookup() -> None:
    async with private_env(ON) as env:
        server = await env.register()
        etag = await _etag(env, server["id"])
        response = await _put(env, server["id"], who=DOMAIN_ADMIN, if_match=etag)
        assert response.status_code == 403
        assert response.json()["reason"] == "customer_scope_required"
        assert await _records(env, SET_OP) == []


async def test_an_oversized_body_is_refused_by_shape() -> None:
    async with private_env(ON) as env:
        server = await env.register()
        response = await _put(env, server["id"], cidrs=["10.1.0.0/16"] * 17)
        assert response.status_code == 422
        bad_chars = await _put(env, server["id"], host="mcp.example.com/evil")
        assert bad_chars.status_code == 422


# -- switch off -----------------------------------------------------------------------------------


async def test_switch_off_refuses_set_and_audits_the_refusal() -> None:
    async with private_env(OFF) as env:
        server = await env.register()
        assert server["private_network_enabled"] is False
        response = await _put(env, server["id"])
        assert response.status_code == 403, response.text
        assert response.json()["reason"] == "private_network_disabled"
        assert (await env.server(server["id"])).json()["private_network"] is None
        records = await _records(env, SET_OP)
    assert _after_detail(records) == ("failed", f"private_network_disabled:host={HOST}:cidrs=2")


async def test_switch_off_shows_a_stored_override_as_inactive_and_clear_still_works() -> None:
    async with private_env(OFF) as env:
        server = await env.register()
        setter = McpRegistry(env.external.store, ON)
        stored = await setter.require(server["id"])
        assert stored.etag is not None
        await setter.set_private_network(
            server["id"], host=HOST, cidrs=tuple(CIDRS), actor="seed", if_match=stored.etag
        )
        view: dict[str, Any] = (await env.server(server["id"])).json()
        assert view["private_network"]["cidrs"] == CIDRS
        assert (view["private_network_enabled"], view["private_network_active"]) == (False, False)
        cleared = await _delete(env, server["id"])
        assert cleared.status_code == 200, cleared.text
        assert cleared.json()["private_network"] is None


# -- composition (item 5): NS_MCP_CLIENT_PRIVATE_NETWORK_ENABLED --------------------------------

_SWITCH = "NS_MCP_CLIENT_PRIVATE_NETWORK_ENABLED"
_CLEARED_PREFIXES = ("NS_AUTH_", "NS_STORE_", "NS_CORS_", "NS_COSMOS_", "NS_COPILOT_", "NS_MCP_")


@pytest.mark.parametrize(
    ("value", "expected"),
    [(None, False), ("", False), ("true", True), ("1", True), ("false", False), ("maybe", False)],
)
def test_the_composed_api_reads_the_switch_and_fails_closed(
    monkeypatch: pytest.MonkeyPatch, value: str | None, expected: bool
) -> None:
    from runtime_planes.planes_helpers import (  # pyright: ignore[reportMissingImports]
        compose_planes,
        configure_auth_env,
    )

    for name in sorted(os.environ):
        if name.startswith(_CLEARED_PREFIXES):
            monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("NS_ENV", "local")
    configure_auth_env(monkeypatch)
    if value is not None:
        monkeypatch.setenv(_SWITCH, value)
    planes = compose_planes()
    plane = planes.composed.app.state.mcp_admin
    assert isinstance(plane, McpAdminPlane)
    assert plane.registry.policy.private_network_enabled is expected
    assert planes.composed.registry.get("mcp_admin").state == "ok"


async def test_other_routes_carry_the_switch_state() -> None:
    async with private_env(ON) as env:
        server = await env.register(SERVER_URL)
        listing = await env.http.get(f"{PREFIX}/servers", headers=env.headers())
        assert listing.status_code == 200
        assert all(item["private_network_enabled"] is True for item in listing.json()["items"])
        assert server["private_network_enabled"] is True
