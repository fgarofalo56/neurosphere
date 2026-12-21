"""ADR-0009 private-network override: CIDR rules, connect-time vetting and registry transitions.

No real DNS: every lookup goes through :class:`StubResolver`. The override is checked against the
addresses a host RESOLVES to at each connection, never against what it answered before.
"""

from __future__ import annotations

import ipaddress
from datetime import timedelta
from typing import Any, cast

import pytest
from azure.cosmos.aio import ContainerProxy
from neurosphere_core.cloud import CloudName
from neurosphere_core.errors import (
    DependencyTransientError,
    ForbiddenError,
    InvalidSchemaError,
    StaleVersionError,
)
from neurosphere_core.mcp import (
    CosmosMcpServerStore,
    InMemoryMcpServerStore,
    McpClientPolicy,
    McpRegistry,
    PrivateNetworkGrant,
    PrivateNetworkOverride,
    RegisteredServer,
    VettedTarget,
    normalize_server_url,
    parse_override_cidrs,
    validate_manifest,
    vet_target,
)
from neurosphere_core.mcp.ssrf import NEVER_OVERRIDABLE_INSIDE, never_overridable_networks

from .mcp_core_helpers import ADMIN, NOW, PUBLIC_V4, SERVER_URL, FakeContainer, StubResolver, tool

HOST = "mcp.example.com"
OTHER_URL = "https://other.example.com/mcp"
CIDRS = ("10.1.0.0/16", "fd12:3456:789a::/48")
ON = McpClientPolicy(cloud=CloudName.COMMERCIAL, private_network_enabled=True)
OFF = McpClientPolicy(cloud=CloudName.COMMERCIAL)
GOV_ON = McpClientPolicy(cloud=CloudName.GOVERNMENT, private_network_enabled=True)
GOV_URL = "https://mcp.contoso.usgovcloudapi.net/mcp"


def _grant(host: str = HOST, cidrs: tuple[str, ...] = CIDRS) -> PrivateNetworkGrant:
    return PrivateNetworkGrant(host=host, networks=parse_override_cidrs(cidrs))


async def _vet(
    answers: list[list[str]], grant: PrivateNetworkGrant | None, url: str = SERVER_URL
) -> VettedTarget:
    parsed = normalize_server_url(url)
    resolver = StubResolver({parsed.host: answers})
    return await vet_target(parsed, resolver, override=grant)


def _registry(policy: McpClientPolicy = ON) -> McpRegistry:
    return McpRegistry(InMemoryMcpServerStore(), policy, clock=lambda: NOW)


# -- set-time CIDR rules --------------------------------------------------------------------------


def test_valid_cidrs_are_normalised() -> None:
    networks = parse_override_cidrs(["10.1.0.0/16", "172.20.4.0/24", "192.168.7.9/32", CIDRS[1]])
    assert [str(n) for n in networks] == [
        "10.1.0.0/16",
        "172.20.4.0/24",
        "192.168.7.9/32",
        "fd12:3456:789a::/48",
    ]


@pytest.mark.parametrize(
    "cidrs",
    [
        [],
        [f"10.{i}.0.0/16" for i in range(9)],  # more than 8
        ["10.0.0.1/8"],  # host bits set
        ["10.0.0.0/8%eth0"],  # zone id
        ["fd12::%1/64"],
        [" 10.0.0.0/8"],
        ["10.0.0.0/8", "10.0.0.0/8"],  # duplicate
        ["not-a-cidr"],
        ["fd12:3456::/32"],  # wider than /48
        ["::/0"],
        [7],
        ["10.0.0.0/8" + "0" * 40],
    ],
)
def test_malformed_or_out_of_bounds_cidrs_are_invalid(cidrs: list[Any]) -> None:
    with pytest.raises(InvalidSchemaError) as info:
        parse_override_cidrs(cidrs)
    assert info.value.reason == "invalid_private_network_override"


def test_a_bare_string_is_not_a_cidr_list() -> None:
    with pytest.raises(InvalidSchemaError):
        parse_override_cidrs("10.0.0.0/8")


@pytest.mark.parametrize(
    "cidr",
    [
        "0.0.0.0/0",
        "8.8.8.0/24",
        "100.64.0.0/10",  # CGNAT is not overridable (owner decision row 2)
        "100.64.1.0/24",
        "169.254.0.0/16",
        "169.254.169.254/32",
        "168.63.129.16/32",
        "127.0.0.0/8",
        "10.0.0.0/7",  # wider than RFC 1918 (covers 11/8)
        "172.0.0.0/8",
        "192.0.0.0/8",
        "224.0.0.0/4",
        "fd00:ec2::/48",  # contains fd00:ec2::254 (AWS metadata)
        "fd00:ec2::254/128",
        "fe80::/64",
        "2001:db8::/48",
        "64:ff9b::/96",  # NAT64
        "::ffff:0:0/96",
        "2606:4700::/48",
    ],
)
def test_cidrs_reaching_never_overridable_ranges_are_refused(cidr: str) -> None:
    with pytest.raises(ForbiddenError) as info:
        parse_override_cidrs([cidr])
    assert info.value.reason == "private_network_cidr_refused"


def test_no_overridable_range_overlaps_a_never_overridable_network_except_listed_holes() -> None:
    rfc1918 = [ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")]
    closed = never_overridable_networks()
    assert not any(r.overlaps(c) for r in rfc1918 for c in closed)
    ula = ipaddress.ip_network("fc00::/7")
    assert [c for c in closed if ula.overlaps(c)] == list(NEVER_OVERRIDABLE_INSIDE)


def test_a_grant_cannot_be_built_around_the_cidr_rules() -> None:
    with pytest.raises(ForbiddenError):
        PrivateNetworkGrant(host=HOST, networks=(ipaddress.IPv4Network("0.0.0.0/0"),))
    with pytest.raises(ValueError, match=r"1\.\.8"):
        PrivateNetworkGrant(host=HOST, networks=())


def test_a_tampered_grant_still_never_opens_closed_categories() -> None:
    grant = _grant()
    wide = (ipaddress.IPv4Network("0.0.0.0/0"), ipaddress.IPv6Network("::/0"))
    object.__setattr__(grant, "networks", wide)
    for raw, reason in [
        ("169.254.169.254", "metadata"),
        ("168.63.129.16", "azure_platform"),
        ("127.0.0.1", "loopback"),
        ("100.64.0.1", "cgnat"),
        ("fd00:ec2::254", "unique_local"),
        ("::1", "loopback"),
        ("64:ff9b::a01:203", "nat64_private"),
    ]:
        assert grant.allows(ipaddress.ip_address(raw), reason) is False, raw
    assert grant.allows(ipaddress.ip_address("10.9.9.9"), "private") is True


def test_scoped_ipv6_answers_are_never_let_through() -> None:
    grant = _grant()
    assert grant.allows(ipaddress.ip_address("fd12:3456:789a::5%eth0"), "unique_local") is False


# -- connect-time vetting -------------------------------------------------------------------------


async def test_answers_inside_the_cidrs_are_vetted_and_pinned() -> None:
    target = await _vet([["10.1.2.3", "fd12:3456:789a::5"]], _grant())
    assert target.addresses == ("10.1.2.3", "fd12:3456:789a::5")
    assert target.host == HOST


async def test_public_and_in_cidr_answers_mixed_are_allowed() -> None:
    target = await _vet([[PUBLIC_V4, "10.1.2.3"]], _grant())
    assert target.addresses == (PUBLIC_V4, "10.1.2.3")


@pytest.mark.parametrize(
    "answers",
    [
        ["10.1.2.3", "169.254.169.254"],  # rebinding answer mixing in-CIDR and metadata
        ["10.1.2.3", "10.9.0.1"],  # private but outside the server's CIDRs
        ["10.9.0.1"],
        ["168.63.129.16"],
        ["10.1.2.3", "127.0.0.1"],
        ["100.64.0.1"],
        ["fd00:ec2::254"],
        ["fd12:3456:789b::1"],  # ULA outside the /48
        ["64:ff9b::a01:203"],  # NAT64 embedding 10.1.2.3
        ["::a01:203"],  # IPv4-compatible 10.1.2.3
        ["::ffff:169.254.169.254"],  # IPv4-mapped metadata
        [PUBLIC_V4, "172.16.0.1"],
    ],
)
async def test_any_address_outside_public_and_the_cidrs_refuses_the_target(
    answers: list[str],
) -> None:
    with pytest.raises(ForbiddenError) as info:
        await _vet([answers], _grant())
    assert info.value.reason == "ssrf_blocked_address"


async def test_ipv4_mapped_answer_inside_the_cidrs_is_pinned_as_ipv4() -> None:
    target = await _vet([["::ffff:10.1.2.3"]], _grant())
    assert target.addresses == ("10.1.2.3",)


async def test_rebinding_is_judged_on_every_connection() -> None:
    parsed = normalize_server_url(SERVER_URL)
    resolver = StubResolver({HOST: [[PUBLIC_V4], ["10.1.2.3"], ["10.200.0.1"]]})
    grant = _grant()
    first = await vet_target(parsed, resolver, override=grant)
    second = await vet_target(parsed, resolver, override=grant)
    assert (first.addresses, second.addresses) == ((PUBLIC_V4,), ("10.1.2.3",))
    with pytest.raises(ForbiddenError):
        await vet_target(parsed, resolver, override=grant)
    assert len(resolver.calls) == 3


async def test_without_a_grant_private_answers_stay_refused() -> None:
    with pytest.raises(ForbiddenError):
        await _vet([["10.1.2.3"]], None)


async def test_a_grant_for_another_host_does_not_apply() -> None:
    with pytest.raises(ForbiddenError):
        await _vet([["10.1.2.3"]], _grant(host="other.example.com"))


async def test_exact_host_bind_is_case_and_trailing_dot_insensitive() -> None:
    target = await _vet([["10.1.2.3"]], _grant(), url="https://MCP.Example.com./mcp")
    assert target.addresses == ("10.1.2.3",)


async def test_ip_literal_urls_never_use_a_grant() -> None:
    with pytest.raises(ForbiddenError) as info:
        await _vet([], _grant(host="10.1.2.3"), url="https://10.1.2.3/mcp")
    assert info.value.reason == "ssrf_blocked_address"


async def test_hostname_rules_are_unchanged_by_a_grant() -> None:
    with pytest.raises(ForbiddenError) as info:
        await _vet([["10.1.2.3"]], _grant(host="mcp.corp.internal"), "https://mcp.corp.internal/")
    assert info.value.reason == "ssrf_blocked_host"


# -- stored shape ---------------------------------------------------------------------------------


def _override(**changes: Any) -> dict[str, Any]:
    base = {"host": HOST, "cidrs": list(CIDRS), "set_by": ADMIN, "set_at": NOW.isoformat()}
    return {**base, **changes}


async def _registered(policy: McpClientPolicy = ON, url: str = SERVER_URL) -> RegisteredServer:
    registry = McpRegistry(InMemoryMcpServerStore(), policy, clock=lambda: NOW)
    return await registry.register(url, display_name="Tools", actor=ADMIN)


async def test_a_pre_prp69_document_loads_through_the_cosmos_row_mapper() -> None:
    container = FakeContainer()
    store = CosmosMcpServerStore(cast(ContainerProxy, container))
    server = await _registered()
    stored = await store.register(server)
    assert "private_network" not in container.items[stored.id]
    loaded = await store.get(stored.id)
    assert loaded is not None
    assert loaded.private_network is None


async def test_a_document_with_an_override_round_trips_through_cosmos() -> None:
    container = FakeContainer()
    store = CosmosMcpServerStore(cast(ContainerProxy, container))
    registry = McpRegistry(store, ON, clock=lambda: NOW)
    server = await registry.register(SERVER_URL, display_name="Tools", actor=ADMIN)
    assert server.etag is not None
    updated = await registry.set_private_network(
        server.id, host=HOST, cidrs=CIDRS, actor=ADMIN, if_match=server.etag
    )
    assert container.items[server.id]["private_network"]["cidrs"] == list(CIDRS)
    loaded = await store.get(server.id)
    assert loaded is not None
    assert loaded.private_network == updated.private_network


@pytest.mark.parametrize(
    "tampered",
    [
        {"host": "other.example.com"},
        {"cidrs": ["0.0.0.0/0"]},
        {"cidrs": ["10.0.0.0/8", "100.64.0.0/10"]},
        {"cidrs": ["10.01.0.0/16"]},
        {"host": "MCP.example.com"},
    ],
)
async def test_an_out_of_band_override_edit_fails_validation(tampered: dict[str, Any]) -> None:
    container = FakeContainer()
    store = CosmosMcpServerStore(cast(ContainerProxy, container))
    server = await store.register(await _registered())
    container.items[server.id]["private_network"] = _override(**tampered)
    with pytest.raises(DependencyTransientError) as info:
        await store.get(server.id)
    assert info.value.status == 502  # upstream_invalid: a tampered row, not "not registered"


def test_the_override_model_refuses_unnormalised_cidrs() -> None:
    with pytest.raises(ValueError, match="normalised"):
        PrivateNetworkOverride.model_validate(_override(cidrs=["FD12:3456:789A::/48"]))


# -- registry transitions -------------------------------------------------------------------------


async def test_switch_off_refuses_set_and_leaves_the_record_unchanged() -> None:
    registry = _registry(OFF)
    server = await registry.register(SERVER_URL, display_name="Tools", actor=ADMIN)
    assert server.etag is not None
    with pytest.raises(ForbiddenError) as info:
        await registry.set_private_network(
            server.id, host=HOST, cidrs=CIDRS, actor=ADMIN, if_match=server.etag
        )
    assert info.value.reason == "private_network_disabled"
    assert await registry.get(server.id) == server


async def test_set_binds_the_exact_host_and_records_who_and_when() -> None:
    registry = _registry()
    server = await registry.register(SERVER_URL, display_name="Tools", actor=ADMIN)
    assert server.etag is not None
    updated = await registry.set_private_network(
        server.id, host=" MCP.Example.COM. ", cidrs=CIDRS, actor=ADMIN, if_match=server.etag
    )
    override = updated.private_network
    assert override is not None
    assert (override.host, override.cidrs, override.set_by, override.set_at) == (
        HOST,
        CIDRS,
        ADMIN,
        NOW,
    )
    assert updated.etag != server.etag


@pytest.mark.parametrize("host", ["other.example.com", "example.com", "mcp.example.com.evil.io"])
async def test_set_refuses_a_host_that_is_not_the_server_host(host: str) -> None:
    registry = _registry()
    server = await registry.register(SERVER_URL, display_name="Tools", actor=ADMIN)
    assert server.etag is not None
    with pytest.raises(InvalidSchemaError) as info:
        await registry.set_private_network(
            server.id, host=host, cidrs=CIDRS, actor=ADMIN, if_match=server.etag
        )
    assert info.value.reason == "invalid_private_network_override"


async def test_set_refuses_an_ip_literal_server() -> None:
    registry = _registry()
    server = await registry.register(f"https://{PUBLIC_V4}/mcp", display_name="IP", actor=ADMIN)
    assert server.etag is not None
    with pytest.raises(InvalidSchemaError):
        await registry.set_private_network(
            server.id, host=PUBLIC_V4, cidrs=CIDRS, actor=ADMIN, if_match=server.etag
        )


async def test_set_refuses_a_stale_etag() -> None:
    registry = _registry()
    server = await registry.register(SERVER_URL, display_name="Tools", actor=ADMIN)
    with pytest.raises(StaleVersionError):
        await registry.set_private_network(
            server.id, host=HOST, cidrs=CIDRS, actor=ADMIN, if_match='"999"'
        )


async def test_clear_works_with_the_switch_off() -> None:
    store = InMemoryMcpServerStore()
    on = McpRegistry(store, ON, clock=lambda: NOW)
    server = await on.register(SERVER_URL, display_name="Tools", actor=ADMIN)
    assert server.etag is not None
    with_override = await on.set_private_network(
        server.id, host=HOST, cidrs=CIDRS, actor=ADMIN, if_match=server.etag
    )
    assert with_override.etag is not None
    off = McpRegistry(store, OFF, clock=lambda: NOW)
    cleared = await off.clear_private_network(server.id, if_match=with_override.etag)
    assert cleared.private_network is None


async def test_update_and_sync_keep_the_override_and_cannot_change_it() -> None:
    registry = _registry()
    server = await registry.register(SERVER_URL, display_name="Tools", actor=ADMIN)
    assert server.etag is not None
    server = await registry.set_private_network(
        server.id, host=HOST, cidrs=CIDRS, actor=ADMIN, if_match=server.etag
    )
    assert server.etag is not None
    renamed = await registry.update(server.id, if_match=server.etag, display_name="Renamed")
    synced, _ = await registry.record_sync(server.id, validate_manifest([tool()]))
    assert renamed.private_network == server.private_network
    assert synced.private_network == server.private_network


async def test_another_server_and_a_new_url_never_inherit_the_override() -> None:
    registry = _registry()
    first = await registry.register(SERVER_URL, display_name="Tools", actor=ADMIN)
    assert first.etag is not None
    first = await registry.set_private_network(
        first.id, host=HOST, cidrs=CIDRS, actor=ADMIN, if_match=first.etag
    )
    moved = await registry.register(OTHER_URL, display_name="Moved", actor=ADMIN)
    assert moved.id != first.id
    assert moved.private_network is None
    assert first.private_network is not None
    # The first server's grant used against the other server's URL is not applied.
    with pytest.raises(ForbiddenError):
        await _vet([["10.1.2.3"]], first.private_network.grant(), url=OTHER_URL)


async def test_government_set_still_runs_the_boundary() -> None:
    store = InMemoryMcpServerStore()
    registry = McpRegistry(store, GOV_ON, clock=lambda: NOW)
    server = await registry.register(GOV_URL, display_name="Gov", actor=ADMIN)
    assert server.etag is not None
    ok = await registry.set_private_network(
        server.id,
        host="mcp.contoso.usgovcloudapi.net",
        cidrs=("10.1.0.0/16",),
        actor=ADMIN,
        if_match=server.etag,
    )
    assert ok.private_network is not None
    assert ok.etag is not None
    narrowed = McpClientPolicy(
        cloud=CloudName.GOVERNMENT,
        government_host_suffixes=(".contoso.us",),
        private_network_enabled=True,
    )
    narrow = McpRegistry(store, narrowed, clock=lambda: NOW + timedelta(minutes=1))
    with pytest.raises(ForbiddenError) as info:
        await narrow.set_private_network(
            server.id,
            host="mcp.contoso.usgovcloudapi.net",
            cidrs=("10.1.0.0/16",),
            actor=ADMIN,
            if_match=ok.etag,
        )
    assert info.value.reason == "outside_government_boundary"


async def test_set_refuses_a_server_registered_for_another_cloud() -> None:
    store = InMemoryMcpServerStore()
    commercial = McpRegistry(store, ON, clock=lambda: NOW)
    server = await commercial.register(SERVER_URL, display_name="Tools", actor=ADMIN)
    assert server.etag is not None
    gov = McpRegistry(store, GOV_ON, clock=lambda: NOW)
    with pytest.raises(ForbiddenError) as info:
        await gov.set_private_network(
            server.id, host=HOST, cidrs=CIDRS, actor=ADMIN, if_match=server.etag
        )
    assert info.value.reason == "cloud_boundary_mismatch"
