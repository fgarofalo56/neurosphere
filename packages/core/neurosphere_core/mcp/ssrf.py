"""SSRF policy for outbound MCP connections: resolve once, vet every address, pin the result.

The URL string is never trusted. :func:`vet_target` refuses blocked hostnames before any lookup,
resolves the host through an injectable :class:`Resolver` port (tests stub DNS; there is no
network in tests) and refuses the target when ANY returned address is blocked. The returned
:class:`VettedTarget` carries the vetted addresses; the API transport connects to those addresses
only and never re-resolves, which is the DNS-rebinding defence (a second lookup that answers
``127.0.0.1`` is never made).

Blocked (clarification 10 plus the ranges no public MCP server can legitimately use):

* IPv4: 0.0.0.0/8, 10/8, 100.64/10 (CGNAT), 127/8, 169.254/16 (incl. 169.254.169.254),
  172.16/12, 192.0.0/24, 192.0.2/24, 192.88.99/24, 192.168/16, 198.18/15, 198.51.100/24,
  203.0.113/24, 224/4 (multicast), 240/4 and 255.255.255.255, Azure platform 168.63.129.16, and
  anything else :attr:`ipaddress.IPv4Address.is_global` rejects.
* IPv6: ::/128, ::1, the IPv4-compatible block ::/96, the SIIT IPv4-translated block
  ::ffff:0:0:0/96 (RFC 2765/6052), fe80::/10, fec0::/10, fc00::/7, ff00::/8, 100::/64,
  2001::/23 (incl. Teredo), 2001:db8::/32, 2002::/16 (6to4), 64:ff9b:1::/48, the SRv6 SID block
  5f00::/16 (RFC 9602), and anything else that is not global. IPv4-mapped addresses
  (``::ffff:a.b.c.d``) are judged and pinned as the embedded IPv4 address, so every IPv4 rule
  above applies to its mapped form; NAT64 ``64:ff9b::/96`` is refused when the embedded IPv4
  address is blocked. The explicit list does not rely on :mod:`ipaddress` registry tables,
  which differ between Python releases.

Per-server private-network override (ADR-0009, PRP-69). A server may carry a
:class:`PrivateNetworkGrant`: its exact host plus up to :data:`MAX_PRIVATE_NETWORK_CIDRS` CIDRs,
each inside RFC 1918 or fc00::/7 (:data:`OVERRIDABLE_NETWORKS`). It is passed to
:func:`vet_target` only when the deployment switch is on, and applies only when the URL host
equals the grant host and the URL is not an IP literal. Every resolved address is still judged at
every connection: an address passes when it is public, or when its block reason is exactly
``private``/``unique_local``, it is inside an overridable range and one of the grant's CIDRs, and
it is not :data:`NEVER_OVERRIDABLE_INSIDE` (fd00:ec2::254). Anything else refuses the whole
target, as without an override. CGNAT, metadata, platform, loopback, link-local, NAT64 and every
other category stay closed; :func:`parse_override_cidrs` refuses a CIDR that reaches them.
"""

from __future__ import annotations

import asyncio
import ipaddress
import socket
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final, Protocol, runtime_checkable

from neurosphere_core.mcp.errors import (
    INVALID_PRIVATE_NETWORK_OVERRIDE,
    MCP_DNS_UNAVAILABLE,
    PRIVATE_NETWORK_CIDR_REFUSED,
    SSRF_BLOCKED_ADDRESS,
    forbidden,
    invalid,
    unavailable,
)
from neurosphere_core.mcp.urls import ServerUrl, check_hostname_allowed

__all__ = [
    "MAX_PRIVATE_NETWORK_CIDRS",
    "MAX_RESOLVED_ADDRESSES",
    "MIN_IPV6_OVERRIDE_PREFIX",
    "NEVER_OVERRIDABLE_INSIDE",
    "OVERRIDABLE_NETWORKS",
    "PrivateNetworkGrant",
    "Resolver",
    "SystemResolver",
    "VettedTarget",
    "blocked_address_reason",
    "canonical_address",
    "never_overridable_networks",
    "parse_override_cidrs",
    "vet_target",
]

IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address
IPNetwork = ipaddress.IPv4Network | ipaddress.IPv6Network

MAX_RESOLVED_ADDRESSES: Final = 32
#: ADR-0009 bounds: CIDRs per server, and the widest IPv6 prefix an override may name.
MAX_PRIVATE_NETWORK_CIDRS: Final = 8
MIN_IPV6_OVERRIDE_PREFIX: Final = 48
_MAX_CIDR_CHARS: Final = 43

_V4: Final[tuple[tuple[ipaddress.IPv4Network, str], ...]] = tuple(
    (ipaddress.IPv4Network(net), reason)
    for net, reason in (
        ("169.254.169.254/32", "metadata"),
        ("168.63.129.16/32", "azure_platform"),
        ("255.255.255.255/32", "broadcast"),
        ("0.0.0.0/8", "this_network"),
        ("10.0.0.0/8", "private"),
        ("100.64.0.0/10", "cgnat"),
        ("127.0.0.0/8", "loopback"),
        ("169.254.0.0/16", "link_local"),
        ("172.16.0.0/12", "private"),
        ("192.0.0.0/24", "ietf_protocol"),
        ("192.0.2.0/24", "documentation"),
        ("192.88.99.0/24", "relay_anycast"),
        ("192.168.0.0/16", "private"),
        ("198.18.0.0/15", "benchmarking"),
        ("198.51.100.0/24", "documentation"),
        ("203.0.113.0/24", "documentation"),
        ("224.0.0.0/4", "multicast"),
        ("240.0.0.0/4", "reserved"),
    )
)

_V6: Final[tuple[tuple[ipaddress.IPv6Network, str], ...]] = tuple(
    (ipaddress.IPv6Network(net), reason)
    for net, reason in (
        ("::/128", "unspecified"),
        ("::1/128", "loopback"),
        ("::/96", "ipv4_compatible"),
        ("::ffff:0:0:0/96", "ipv4_translated"),
        ("fe80::/10", "link_local"),
        ("fec0::/10", "site_local"),
        ("fc00::/7", "unique_local"),
        ("ff00::/8", "multicast"),
        ("100::/64", "discard"),
        ("2001::/23", "ietf_protocol"),
        ("2001:db8::/32", "documentation"),
        ("2002::/16", "6to4"),
        ("64:ff9b:1::/48", "nat64_local"),
        ("5f00::/16", "srv6_sid"),
    )
)
_NAT64: Final = ipaddress.IPv6Network("64:ff9b::/96")

#: ADR-0009 row 2: the only ranges an override may open (RFC 1918 and unique local IPv6).
OVERRIDABLE_NETWORKS: Final[tuple[IPNetwork, ...]] = (
    ipaddress.IPv4Network("10.0.0.0/8"),
    ipaddress.IPv4Network("172.16.0.0/12"),
    ipaddress.IPv4Network("192.168.0.0/16"),
    ipaddress.IPv6Network("fc00::/7"),
)
#: Inside an overridable range but never opened: the AWS instance metadata IPv6 address.
NEVER_OVERRIDABLE_INSIDE: Final[tuple[IPNetwork, ...]] = (
    ipaddress.IPv6Network("fd00:ec2::254/128"),
)
#: Block reasons an override can lift. Every other reason stays closed.
_OVERRIDABLE_REASONS: Final = frozenset({"private", "unique_local"})


def canonical_address(address: IPAddress) -> IPAddress:
    """IPv4-mapped IPv6 collapses to its IPv4 address; everything else is unchanged."""
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        return address.ipv4_mapped
    return address


def _v4_reason(address: ipaddress.IPv4Address) -> str | None:
    for network, reason in _V4:
        if address in network:
            return reason
    return None if address.is_global else "non_global"


def _v6_reason(address: ipaddress.IPv6Address) -> str | None:
    if address in _NAT64:
        embedded = _v4_reason(ipaddress.IPv4Address(int(address) & 0xFFFFFFFF))
        if embedded is not None:
            return f"nat64_{embedded}"
    for network, reason in _V6:
        if address in network:
            return reason
    return None if address.is_global else "non_global"


def blocked_address_reason(address: IPAddress) -> str | None:
    """The block category for ``address``, or ``None`` when it is a public unicast address."""
    address = canonical_address(address)
    if isinstance(address, ipaddress.IPv4Address):
        return _v4_reason(address)
    return _v6_reason(address)


def never_overridable_networks() -> tuple[IPNetwork, ...]:
    """Every blocked network an override must never reach (all but the private/ULA rows)."""
    closed: list[IPNetwork] = [net for net, reason in _V4 if reason not in _OVERRIDABLE_REASONS]
    closed.extend(net for net, reason in _V6 if reason not in _OVERRIDABLE_REASONS)
    closed.append(_NAT64)
    closed.extend(NEVER_OVERRIDABLE_INSIDE)
    return tuple(closed)


def _cidr_refused(detail: str) -> Exception:
    return forbidden(PRIVATE_NETWORK_CIDR_REFUSED, detail)


def _cidr_invalid(detail: str) -> Exception:
    return invalid(INVALID_PRIVATE_NETWORK_OVERRIDE, detail)


def _check_override_network(network: IPNetwork) -> None:
    """Refuse a network outside the overridable ranges or touching a never-overridable one."""
    if isinstance(network, ipaddress.IPv6Network) and network.prefixlen < MIN_IPV6_OVERRIDE_PREFIX:
        raise _cidr_invalid(f"IPv6 CIDRs must be /{MIN_IPV6_OVERRIDE_PREFIX} or narrower")
    inside = False
    for allowed in OVERRIDABLE_NETWORKS:
        if isinstance(network, ipaddress.IPv4Network) and isinstance(
            allowed, ipaddress.IPv4Network
        ):
            inside = inside or network.subnet_of(allowed)
        elif isinstance(network, ipaddress.IPv6Network) and isinstance(
            allowed, ipaddress.IPv6Network
        ):
            inside = inside or network.subnet_of(allowed)
    if not inside:
        raise _cidr_refused("CIDR is outside 10/8, 172.16/12, 192.168/16 and fc00::/7")
    if any(network.overlaps(closed) for closed in never_overridable_networks()):
        raise _cidr_refused("CIDR overlaps a range that can never be overridden")


def _parse_cidr(raw: object) -> IPNetwork:
    if not isinstance(raw, str) or not raw or len(raw) > _MAX_CIDR_CHARS:
        raise _cidr_invalid(f"each CIDR must be a string of 1..{_MAX_CIDR_CHARS} characters")
    if not raw.isascii() or "%" in raw or raw.strip() != raw:
        raise _cidr_invalid("CIDR must be plain ASCII with no zone id or whitespace")
    try:
        return ipaddress.ip_network(raw, strict=True)
    except ValueError:
        raise _cidr_invalid("CIDR is not a valid network with no host bits set") from None


def parse_override_cidrs(cidrs: Sequence[object]) -> tuple[IPNetwork, ...]:
    """Validate an override's CIDR list (ADR-0009): 1..8 unique networks, each overridable.

    ``invalid_schema`` ``invalid_private_network_override`` for syntax, count, prefix and
    duplicates; ``forbidden`` ``private_network_cidr_refused`` for a network outside the
    overridable ranges or overlapping a never-overridable range (0.0.0.0/0, ::/0, CGNAT,
    metadata, link-local, fd00::/8 and so on).
    """
    if isinstance(cidrs, str) or not 1 <= len(cidrs) <= MAX_PRIVATE_NETWORK_CIDRS:
        raise _cidr_invalid(f"an override needs 1..{MAX_PRIVATE_NETWORK_CIDRS} CIDRs")
    networks: list[IPNetwork] = []
    for raw in cidrs:
        network = _parse_cidr(raw)
        _check_override_network(network)
        if network in networks:
            raise _cidr_invalid("CIDRs must be unique")
        networks.append(network)
    return tuple(networks)


@dataclass(frozen=True, slots=True)
class PrivateNetworkGrant:
    """The connect-time form of a stored override: exact host plus vetted networks.

    Built by ``PrivateNetworkOverride.grant()``; construction re-checks every network, so a
    hand-built grant cannot name 0.0.0.0/0 or a metadata range.
    """

    host: str
    networks: tuple[IPNetwork, ...]

    def __post_init__(self) -> None:
        if not self.host or not 1 <= len(self.networks) <= MAX_PRIVATE_NETWORK_CIDRS:
            raise ValueError("a private-network grant needs a host and 1..8 networks")
        for network in self.networks:
            _check_override_network(network)

    def allows(self, address: IPAddress, reason: str) -> bool:
        """True only for a private/ULA address inside an overridable range and a grant CIDR."""
        address = canonical_address(address)
        if reason not in _OVERRIDABLE_REASONS:
            return False
        if isinstance(address, ipaddress.IPv6Address) and address.scope_id is not None:
            return False  # a zone id could steer the socket to another interface
        if not any(address in network for network in OVERRIDABLE_NETWORKS):
            return False
        if any(address in network for network in NEVER_OVERRIDABLE_INSIDE):
            return False
        return any(address in network for network in self.networks)


@runtime_checkable
class Resolver(Protocol):
    """DNS port. Returns textual IP addresses for ``host`` (any family, any order)."""

    async def resolve(self, host: str, port: int) -> Sequence[str]: ...


class SystemResolver:
    """The platform resolver (``getaddrinfo``, TCP). Production default; never used in tests."""

    async def resolve(self, host: str, port: int) -> Sequence[str]:
        infos = await asyncio.get_running_loop().getaddrinfo(
            host, port, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP
        )
        return [str(info[4][0]) for info in infos]


@dataclass(frozen=True, slots=True)
class VettedTarget:
    """A host whose every resolved address passed the policy. Connect to ``addresses`` only."""

    host: str
    port: int
    addresses: tuple[str, ...]
    url: str


def _parse(raw: str) -> IPAddress:
    try:
        return canonical_address(ipaddress.ip_address(raw))
    except ValueError:
        raise forbidden(
            SSRF_BLOCKED_ADDRESS, "server host resolved to an unparseable address"
        ) from None


async def _lookup(url: ServerUrl, resolver: Resolver, seconds: float) -> Sequence[str]:
    try:
        async with asyncio.timeout(seconds):
            return await resolver.resolve(url.host, url.port)
    except (OSError, TimeoutError, UnicodeError) as exc:
        raise unavailable(MCP_DNS_UNAVAILABLE, "server host could not be resolved") from exc


def _grant_applies(grant: PrivateNetworkGrant, url: ServerUrl) -> bool:
    """Exact-host bind: a DNS-name URL whose normalised host equals the grant host."""
    if url.ip_literal:
        return False
    return url.host.lower().rstrip(".") == grant.host.lower().rstrip(".")


async def vet_target(
    url: ServerUrl,
    resolver: Resolver,
    *,
    dns_timeout_seconds: float = 5.0,
    override: PrivateNetworkGrant | None = None,
) -> VettedTarget:
    """Resolve ``url.host`` once and refuse when any address is blocked (see module docstring).

    ``override`` (ADR-0009) is honoured only for a DNS-name URL whose host equals the grant's
    host; the caller passes it only when the deployment switch is on. It never relaxes the
    hostname rules, IP literals or any block reason other than ``private``/``unique_local``.

    Raises ``forbidden`` (``ssrf_blocked_host`` / ``ssrf_blocked_address``) for policy refusals
    and ``dependency_transient`` (``mcp_dns_unavailable``) when resolution fails or is empty.
    """
    check_hostname_allowed(url)
    grant = override if override is not None and _grant_applies(override, url) else None
    raw = [url.host] if url.ip_literal else list(await _lookup(url, resolver, dns_timeout_seconds))
    if not raw:
        raise unavailable(MCP_DNS_UNAVAILABLE, "server host resolved to no address")
    if len(raw) > MAX_RESOLVED_ADDRESSES:
        raise unavailable(MCP_DNS_UNAVAILABLE, "server host resolved to too many addresses")
    vetted: list[str] = []
    for item in raw:
        address = _parse(item)
        reason = blocked_address_reason(address)
        if reason is not None and not (grant is not None and grant.allows(address, reason)):
            raise forbidden(
                SSRF_BLOCKED_ADDRESS, f"server host resolves to a blocked address range ({reason})"
            )
        text = address.compressed
        if text not in vetted:
            vetted.append(text)
    return VettedTarget(host=url.host, port=url.port, addresses=tuple(vetted), url=url.url)
