"""External MCP client with an ADR-0009 private-network override (PRP-69 item 3).

In-process only: the external server is a real SDK ``MCPServer`` behind ``httpx2.ASGITransport``
and DNS is a stub. The client must pass a server's override to ``vet_target`` only when the
deployment switch is on, judge every resolved address at every connection, and hand the
transport factory nothing but vetted addresses.
"""

from __future__ import annotations

from collections.abc import Sequence

import httpx2
import pytest
from client_fixtures import (  # pyright: ignore[reportMissingImports]
    ADMIN,
    GOV_SERVER_URL,
    PUBLIC_V4,
    SERVER_URL,
    Harness,
    harness,
    make_scope,
)
from neurosphere_api.mcp.client import ExternalMcpClient
from neurosphere_core.cloud import CloudName
from neurosphere_core.errors import ForbiddenError
from neurosphere_core.mcp import McpClientPolicy, McpRegistry, TransportLimits, VettedTarget

HOST = "mcp.example.com"
OTHER_URL = "https://other.example.com/mcp"
CIDRS = ("10.1.0.0/16",)
ON = McpClientPolicy(cloud=CloudName.COMMERCIAL, private_network_enabled=True)
OFF = McpClientPolicy(cloud=CloudName.COMMERCIAL)
GOV_ON = McpClientPolicy(cloud=CloudName.GOVERNMENT, private_network_enabled=True)


async def _with_override(
    h: Harness, url: str = SERVER_URL, host: str = HOST, cidrs: Sequence[str] = CIDRS
) -> str:
    """Register ``url`` and set its override through a switch-on registry on the same store."""
    policy = McpClientPolicy(cloud=h.registry.policy.cloud, private_network_enabled=True)
    setter = McpRegistry(h.store, policy)
    server = await setter.register(url, display_name="Private", actor=ADMIN)
    assert server.etag is not None
    await setter.set_private_network(
        server.id, host=host, cidrs=tuple(cidrs), actor=ADMIN, if_match=server.etag
    )
    return server.id


def _no_transport(target: VettedTarget, limits: TransportLimits) -> httpx2.AsyncBaseTransport:
    raise AssertionError("a refused target must never reach the transport factory")


async def test_switch_on_connects_only_to_the_vetted_private_addresses() -> None:
    async with harness(policy=ON, answers={HOST: [["10.1.2.3"]]}) as h:
        server_id = await _with_override(h)
        manifest = await h.client.fetch_manifest(server_id)
        assert sorted(manifest.by_name()) == ["lookup", "stats"]
        assert [t.addresses for t in h.targets] == [("10.1.2.3",)]
        assert all(t.host == HOST for t in h.targets)


async def test_switch_on_call_tool_works_end_to_end_through_the_override() -> None:
    async with harness(policy=ON, answers={HOST: [["10.1.2.3", PUBLIC_V4]]}) as h:
        server_id = await _with_override(h)
        await h.approve_all(server_id)
        result = await h.client.call_tool(make_scope(), server_id, "lookup", {"record_id": "7"})
        assert result.provenance.server_id == server_id
        assert {t.addresses for t in h.targets} == {("10.1.2.3", PUBLIC_V4)}


async def test_switch_off_ignores_a_stored_override() -> None:
    async with harness(policy=OFF, answers={HOST: [["10.1.2.3"]]}) as h:
        server_id = await _with_override(h)
        stored = await h.registry.require(server_id)
        assert stored.private_network is not None
        with pytest.raises(ForbiddenError) as info:
            await h.client.fetch_manifest(server_id)
        assert info.value.reason == "ssrf_blocked_address"
        assert h.targets == []


@pytest.mark.parametrize(
    "answers",
    [
        ["10.1.2.3", "169.254.169.254"],
        ["10.1.2.3", "10.2.0.1"],
        ["168.63.129.16"],
        ["::ffff:127.0.0.1"],
        ["64:ff9b::a01:203"],
    ],
)
async def test_any_answer_outside_public_and_the_cidrs_refuses_before_connecting(
    answers: list[str],
) -> None:
    async with harness(policy=ON, answers={HOST: [answers]}) as h:
        server_id = await _with_override(h)
        with pytest.raises(ForbiddenError) as info:
            await h.client.fetch_manifest(server_id)
        assert info.value.reason == "ssrf_blocked_address"
        assert h.targets == []


async def test_dns_rebinding_between_connections_is_refused() -> None:
    answers = {HOST: [[PUBLIC_V4], ["10.1.2.3"], ["169.254.169.254"]]}
    async with harness(policy=ON, answers=answers) as h:
        server_id = await _with_override(h)
        await h.client.fetch_manifest(server_id)
        await h.client.fetch_manifest(server_id)
        with pytest.raises(ForbiddenError):
            await h.client.fetch_manifest(server_id)
        assert [t.addresses for t in h.targets] == [(PUBLIC_V4,), ("10.1.2.3",)]
        assert h.resolver.calls == [HOST, HOST, HOST]


async def test_another_server_cannot_use_the_override() -> None:
    answers = {HOST: [["10.1.2.3"]], "other.example.com": [["10.1.2.3"]]}
    async with harness(policy=ON, answers=answers) as h:
        await _with_override(h)
        other = await h.registry.register(OTHER_URL, display_name="Other", actor=ADMIN)
        with pytest.raises(ForbiddenError) as info:
            await h.client.fetch_manifest(other.id)
        assert info.value.reason == "ssrf_blocked_address"


async def test_government_boundary_runs_before_the_override_is_considered() -> None:
    gov_host = "tools.contoso.azure.us"
    async with harness(policy=GOV_ON, answers={gov_host: [["10.1.2.3"]]}) as h:
        server_id = await _with_override(h, url=GOV_SERVER_URL, host=gov_host)
        await h.client.fetch_manifest(server_id)  # inside the boundary: allowed
        narrowed = McpClientPolicy(
            cloud=CloudName.GOVERNMENT,
            government_host_suffixes=(".usgovcloudapi.net",),
            private_network_enabled=True,
        )
        client = ExternalMcpClient(
            McpRegistry(h.store, narrowed), resolver=h.resolver, transport_factory=_no_transport
        )
        calls_before = len(h.resolver.calls)
        with pytest.raises(ForbiddenError) as info:
            await client.fetch_manifest(server_id)
        assert info.value.reason == "outside_government_boundary"
        assert len(h.resolver.calls) == calls_before


async def test_a_commercial_registry_never_serves_a_government_override() -> None:
    gov_host = "tools.contoso.azure.us"
    async with harness(policy=GOV_ON, answers={gov_host: [["10.1.2.3"]]}) as h:
        server_id = await _with_override(h, url=GOV_SERVER_URL, host=gov_host)
        client = ExternalMcpClient(
            McpRegistry(h.store, ON), resolver=h.resolver, transport_factory=_no_transport
        )
        with pytest.raises(ForbiddenError) as info:
            await client.fetch_manifest(server_id)
        assert info.value.reason == "cloud_boundary_mismatch"
