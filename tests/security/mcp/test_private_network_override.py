"""Security suite for the ADR-0009 private-network override (PRP-69 item 7, threat model AC-3).

Attacks the override the way the reviewer would: DNS rebinding at connect time, cross-server
reuse, never-overridable ranges inside a listed CIDR, IPv4-mapped / NAT64 / zone-id smuggling,
Government boundary bypass, the switch-off path, and any write path other than the audited admin
service. DNS is a stub (no real resolution anywhere); sockets are a recording fake backend.
"""

from __future__ import annotations

import ast
import ipaddress
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any, Final, cast

import httpcore2
import pytest
from neurosphere_api.mcp.client import ExternalMcpClient, PinnedNetworkBackend
from neurosphere_core.cloud import CloudName
from neurosphere_core.errors import ForbiddenError, NeuroSphereError
from neurosphere_core.mcp import (
    InMemoryMcpServerStore,
    McpClientPolicy,
    McpRegistry,
    PrivateNetworkGrant,
    RegisteredServer,
    VettedTarget,
    normalize_server_url,
    parse_override_cidrs,
    vet_target,
)
from neurosphere_core.mcp.ssrf import never_overridable_networks

_REPO: Final = Path(__file__).resolve().parents[3]
ADMIN: Final = "commercial:contoso:entra:person:p-00000000000000aa"
HOST: Final = "mcp.example.com"
URL: Final = f"https://{HOST}/mcp"
OTHER_URL: Final = "https://other.example.com/mcp"
PUBLIC: Final = "93.184.215.14"
CIDRS: Final = ("10.1.0.0/16", "fd12:3456:789a::/48")
ON: Final = McpClientPolicy(cloud=CloudName.COMMERCIAL, private_network_enabled=True)
OFF: Final = McpClientPolicy(cloud=CloudName.COMMERCIAL)


class StubResolver:
    """Each lookup pops the next answer for the host (the last one repeats). No real DNS."""

    def __init__(self, answers: dict[str, Sequence[Sequence[str]]]) -> None:
        self.answers = {k: [list(a) for a in v] for k, v in answers.items()}
        self.calls: list[str] = []

    async def resolve(self, host: str, port: int) -> Sequence[str]:
        self.calls.append(host)
        queue = self.answers.get(host)
        if not queue:
            raise OSError("no such host")
        return queue.pop(0) if len(queue) > 1 else queue[0]


class RecordingBackend(httpcore2.AsyncNetworkBackend):
    """Records every address a socket would be opened to; never opens one."""

    def __init__(self) -> None:
        self.connected: list[str] = []

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,  # noqa: ASYNC109 - httpcore2 backend signature
        local_address: str | None = None,
        socket_options: Iterable[Any] | None = None,
    ) -> httpcore2.AsyncNetworkStream:
        self.connected.append(host)
        return cast(httpcore2.AsyncNetworkStream, object())

    async def connect_unix_socket(
        self,
        path: str,
        timeout: float | None = None,  # noqa: ASYNC109
        socket_options: Iterable[Any] | None = None,
    ) -> httpcore2.AsyncNetworkStream:
        raise AssertionError("never used")

    async def sleep(self, seconds: float) -> None:
        return None


def _grant(host: str = HOST, cidrs: Sequence[str] = CIDRS) -> PrivateNetworkGrant:
    return PrivateNetworkGrant(host=host, networks=parse_override_cidrs(tuple(cidrs)))


async def _server_with_override(
    store: InMemoryMcpServerStore, url: str = URL, cidrs: Sequence[str] = CIDRS
) -> RegisteredServer:
    registry = McpRegistry(store, ON)
    server = await registry.register(url, display_name="Private", actor=ADMIN)
    assert server.etag is not None
    return await registry.set_private_network(
        server.id,
        host=normalize_server_url(url).host,
        cidrs=tuple(cidrs),
        actor=ADMIN,
        if_match=server.etag,
    )


# -- DNS rebinding: judged on the addresses actually connected to ---------------------------------


async def test_the_socket_only_ever_opens_to_addresses_vetted_at_this_connection() -> None:
    resolver = StubResolver({HOST: [["10.1.2.3"], ["169.254.169.254"]]})
    url = normalize_server_url(URL)
    target = await vet_target(url, resolver, override=_grant())
    recorder = RecordingBackend()
    backend = PinnedNetworkBackend(target, inner=recorder)
    await backend.connect_tcp(HOST, 443)
    assert recorder.connected == ["10.1.2.3"]
    # The next connection re-resolves, gets the metadata answer and is refused before any socket.
    with pytest.raises(ForbiddenError):
        await vet_target(url, resolver, override=_grant())
    # A pinned backend never follows a request for another host or a raw private IP.
    for other in ("other.example.com", "10.1.2.4", "169.254.169.254"):
        with pytest.raises(httpcore2.ConnectError):
            await backend.connect_tcp(other, 443)
    assert recorder.connected == ["10.1.2.3"]


@pytest.mark.parametrize(
    "answers",
    [
        ["10.1.2.3", "169.254.169.254"],
        ["10.1.2.3", "168.63.129.16"],
        ["10.1.2.3", "10.2.0.1"],
        ["fd12:3456:789a::1", "fd00:ec2::254"],
        ["::ffff:169.254.169.254"],
        ["::ffff:127.0.0.1"],
        ["64:ff9b::a01:203"],
        ["64:ff9b::a9fe:a9fe"],
        ["::a01:203"],
        ["100.64.0.1"],
        ["fe80::1"],
        ["127.0.0.1"],
    ],
)
async def test_mixed_or_smuggled_answers_refuse_the_whole_target(answers: list[str]) -> None:
    with pytest.raises(ForbiddenError) as info:
        await vet_target(
            normalize_server_url(URL), StubResolver({HOST: [answers]}), override=_grant()
        )
    assert info.value.reason == "ssrf_blocked_address"


def test_zone_ids_never_pass_a_grant() -> None:
    grant = _grant()
    scoped = ipaddress.ip_address("fd12:3456:789a::1%eth0")
    assert grant.allows(scoped, "unique_local") is False


# -- never-overridable ranges ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "cidr",
    [
        "0.0.0.0/0",
        "::/0",
        "0.0.0.0/1",
        "8.0.0.0/7",
        "100.64.0.0/10",
        "169.254.0.0/16",
        "168.63.129.0/24",
        "fd00:ec2::/48",
        "fe80::/64",
        "64:ff9b::/96",
        "::ffff:a00:0/104",
        "2002:a00::/24",
        "10.0.0.0/7",
    ],
)
def test_set_time_refuses_a_cidr_that_reaches_a_closed_range(cidr: str) -> None:
    with pytest.raises(NeuroSphereError):
        parse_override_cidrs((cidr,))


def test_even_a_tampered_all_addresses_grant_keeps_every_closed_range_shut() -> None:
    grant = _grant()
    object.__setattr__(
        grant, "networks", (ipaddress.IPv4Network("0.0.0.0/0"), ipaddress.IPv6Network("::/0"))
    )
    from neurosphere_core.mcp import blocked_address_reason

    for network in never_overridable_networks():
        for address in (network.network_address, network.broadcast_address):
            reason = blocked_address_reason(address)
            if reason is None:
                continue  # e.g. a NAT64 prefix whose embedded IPv4 is public; not a block
            assert grant.allows(address, reason) is False, (str(network), str(address))


# -- exact-host bind, cross-server reuse ----------------------------------------------------------


async def test_an_override_cannot_be_used_by_another_server_or_another_url() -> None:
    store = InMemoryMcpServerStore()
    first = await _server_with_override(store)
    second = await McpRegistry(store, ON).register(OTHER_URL, display_name="Other", actor=ADMIN)
    assert second.private_network is None
    assert first.private_network is not None
    resolver = StubResolver({"other.example.com": [["10.1.2.3"]], HOST: [["10.1.2.3"]]})
    client = ExternalMcpClient(McpRegistry(store, ON), resolver=resolver, transport_factory=_none)
    with pytest.raises(ForbiddenError) as info:
        await client.fetch_manifest(second.id)
    assert info.value.reason == "ssrf_blocked_address"
    # Feeding the first server's grant to the other URL does not apply it either.
    with pytest.raises(ForbiddenError):
        await vet_target(
            normalize_server_url(OTHER_URL), resolver, override=first.private_network.grant()
        )


def _none(target: VettedTarget, limits: Any) -> Any:
    raise AssertionError(f"no transport may be built for a refused target ({target.host})")


# -- switch off: byte-for-byte the PRP-22 behaviour -----------------------------------------------

_CORPUS: Final = [
    [PUBLIC],
    ["10.1.2.3"],
    [PUBLIC, "10.1.2.3"],
    ["169.254.169.254"],
    ["fd12:3456:789a::1"],
    ["::ffff:10.1.2.3"],
]


async def _outcome(policy: McpClientPolicy, answers: list[str]) -> tuple[str, Any]:
    store = InMemoryMcpServerStore()
    server = await _server_with_override(store)
    targets: list[VettedTarget] = []

    def capture(target: VettedTarget, limits: Any) -> Any:
        targets.append(target)
        raise RuntimeError("stop after vetting")

    client = ExternalMcpClient(
        McpRegistry(store, policy),
        resolver=StubResolver({HOST: [answers]}),
        transport_factory=capture,
    )
    try:
        await client.fetch_manifest(server.id)
    except ForbiddenError as exc:
        return ("forbidden", exc.reason)
    except NeuroSphereError as exc:
        return ("connected", targets[0].addresses if targets else exc.reason)
    return ("connected", targets[0].addresses)


async def _baseline(answers: list[str]) -> tuple[str, Any]:
    try:
        target = await vet_target(normalize_server_url(URL), StubResolver({HOST: [answers]}))
    except ForbiddenError as exc:
        return ("forbidden", exc.reason)
    return ("connected", target.addresses)


@pytest.mark.parametrize("answers", _CORPUS)
async def test_switch_off_matches_the_no_override_policy_exactly(answers: list[str]) -> None:
    assert await _outcome(OFF, answers) == await _baseline(answers)


async def test_switch_off_refuses_a_new_override() -> None:
    store = InMemoryMcpServerStore()
    server = await McpRegistry(store, OFF).register(URL, display_name="P", actor=ADMIN)
    assert server.etag is not None
    with pytest.raises(ForbiddenError) as info:
        await McpRegistry(store, OFF).set_private_network(
            server.id, host=HOST, cidrs=CIDRS, actor=ADMIN, if_match=server.etag
        )
    assert info.value.reason == "private_network_disabled"


# -- Government ----------------------------------------------------------------------------------


async def test_government_override_never_reaches_outside_the_boundary_or_commercial() -> None:
    gov_url = "https://tools.contoso.azure.us/mcp"
    store = InMemoryMcpServerStore()
    gov_on = McpClientPolicy(cloud=CloudName.GOVERNMENT, private_network_enabled=True)
    registry = McpRegistry(store, gov_on)
    server = await registry.register(gov_url, display_name="Gov", actor=ADMIN)
    assert server.etag is not None
    server = await registry.set_private_network(
        server.id,
        host="tools.contoso.azure.us",
        cidrs=("10.1.0.0/16",),
        actor=ADMIN,
        if_match=server.etag,
    )
    resolver = StubResolver({"tools.contoso.azure.us": [["10.1.2.3"]]})
    narrowed = McpClientPolicy(
        cloud=CloudName.GOVERNMENT,
        government_host_suffixes=(".usgovcloudapi.net",),
        private_network_enabled=True,
    )
    for policy, reason in (
        (narrowed, "outside_government_boundary"),
        (ON, "cloud_boundary_mismatch"),
    ):
        client = ExternalMcpClient(
            McpRegistry(store, policy), resolver=resolver, transport_factory=_none
        )
        with pytest.raises(ForbiddenError) as info:
            await client.fetch_manifest(server.id)
        assert info.value.reason == reason
    assert resolver.calls == []  # the boundary refuses before any DNS lookup


# -- no other write path --------------------------------------------------------------------------

_WRITERS: Final = frozenset({"set_private_network", "apply_private_network"})
#: The only modules allowed to call the override writers: the PUT route (deployment-scoped
#: ``config.manage`` dependency), the audited admin service, and the core registry/store.
_ALLOWED: Final = frozenset(
    {
        "packages/core/neurosphere_core/mcp/store.py",
        "packages/core/neurosphere_core/mcp/service.py",
        "services/api/neurosphere_api/mcp/admin/service.py",
        "services/api/neurosphere_api/mcp/admin/router.py",
    }
)
_ROOTS: Final = ("packages", "services", "connectors", "scripts")


def _product_sources() -> Iterable[Path]:
    for root in _ROOTS:
        for path in (_REPO / root).rglob("*.py"):
            parts = set(path.relative_to(_REPO).parts)
            if parts & {"tests", "node_modules", ".venv", "__pycache__"}:
                continue
            yield path


def test_only_the_audited_admin_service_can_set_an_override() -> None:
    callers: set[str] = set()
    for path in _product_sources():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                func = node.func
                name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)
                if name in _WRITERS:
                    callers.add(path.relative_to(_REPO).as_posix())
    assert callers == _ALLOWED


def test_no_copilot_mcp_server_or_action_module_imports_the_admin_service() -> None:
    roots = [
        _REPO / "services/api/neurosphere_api/copilot",
        _REPO / "services/api/neurosphere_api/mcp/server",
        _REPO / "packages/core/neurosphere_core/actions",
        _REPO / "services/workers",
    ]
    offenders: list[str] = []
    for root in roots:
        for path in root.rglob("*.py"):
            if "tests" in path.relative_to(_REPO).parts:
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                module = node.module if isinstance(node, ast.ImportFrom) else None
                names = [a.name for a in node.names] if isinstance(node, ast.Import) else []
                if any(m and m.startswith("neurosphere_api.mcp.admin") for m in [module, *names]):
                    offenders.append(path.relative_to(_REPO).as_posix())
    assert offenders == []
