"""``EgressGuardedTransport``: the only HTTP path a connector has (PRP-117).

Rules, checked before any DNS lookup or socket:

* https only, default port only, no userinfo;
* the host equals an ``allowed_hosts`` entry or is a DNS-label suffix of one (``api.github.com``
  under ``github.com``; never ``evilgithub.com``, never ``api.github.com.evil.test``). Case and a
  trailing dot are normalised; an IP literal never matches.

Then the target is vetted with the MCP SSRF resolver (every resolved address must be public) and
the connection is PINNED: an ``httpcore`` pool whose network backend connects only to the vetted
addresses and never resolves a name. TLS still verifies the ORIGINAL hostname (the request origin
host is the SNI and certificate name). A redirect to another host (or to http) is refused, not
followed. Proxy environment variables are ignored (``trust_env=False``).

Refusals raise :class:`EgressRefusedError` with a fixed message: no URL, host or header in it.
"""

from __future__ import annotations

import logging
import ssl
from collections import Counter
from collections.abc import AsyncIterable, AsyncIterator, Iterable, Sequence
from typing import Any, Final, cast

import httpcore
import httpx
from neurosphere_core.errors import NeuroSphereError
from neurosphere_core.mcp import VettedTarget, normalize_server_url, vet_target
from neurosphere_core.mcp.ssrf import Resolver, SystemResolver

from neurosphere_workers.connector_runner.reasons import EgressRefusedError

__all__ = [
    "EgressGuardedTransport",
    "PinnedNetworkBackend",
    "build_http_client",
    "host_allowed",
    "normalize_host",
]

_LOGGERS: Final = (
    "httpx",
    "httpcore",
    "httpcore.connection",
    "httpcore.http11",
    "httpcore.http2",
    "httpcore.proxy",
)
#: Hosts of the live guarded transports (reference counted). Only records that name one of them
#: are dropped, so other users of httpx in the process keep their logging.
_ACTIVE_HOSTS: Final[Counter[str]] = Counter()


class _DropRunnerRequests(logging.Filter):
    """httpx logs ``HTTP Request: GET <full URL>`` at INFO, and vendor URLs can carry user ids.

    Nothing from a connector's request is logged but kind, config id and a reason code, so a record
    that names a host the runner may call is dropped (httpx and the httpcore trace loggers).
    """

    def filter(self, record: logging.LogRecord) -> bool:
        if not _ACTIVE_HOSTS:
            return True
        try:
            text = record.getMessage().lower()
        except Exception:
            return False
        return not any(host in text for host in _ACTIVE_HOSTS)


_FILTER: Final = _DropRunnerRequests()
for _name in _LOGGERS:
    logging.getLogger(_name).addFilter(_FILTER)

_REDIRECTS: Final = frozenset({301, 302, 303, 307, 308})
REFUSED_HOST: Final = "egress_host_not_allowed"
REFUSED_REQUEST: Final = "egress_request_refused"
REFUSED_TARGET: Final = "egress_target_blocked"
REFUSED_REDIRECT: Final = "egress_redirect_refused"


def normalize_host(host: str) -> str:
    """Lowercase and drop ONE trailing dot."""
    host = host.strip().lower()
    return host[:-1] if host.endswith(".") else host


def host_allowed(host: str, allowed_hosts: Iterable[str]) -> bool:
    """Equal to an entry, or a DNS-label suffix of one. Never a substring test."""
    candidate = normalize_host(host)
    if not candidate or ".." in candidate or candidate.startswith(".") or " " in candidate:
        return False
    for entry in allowed_hosts:
        allowed = normalize_host(entry)
        if allowed and (candidate == allowed or candidate.endswith("." + allowed)):
            return True
    return False


def _default_backend() -> httpcore.AsyncNetworkBackend:
    return cast(httpcore.AsyncNetworkBackend, httpcore.AnyIOBackend())


class PinnedNetworkBackend(httpcore.AsyncNetworkBackend):
    """Connects to the vetted addresses of one host and port; refuses everything else."""

    def __init__(
        self, target: VettedTarget, inner: httpcore.AsyncNetworkBackend | None = None
    ) -> None:
        if not target.addresses:
            raise ValueError("a pinned backend needs at least one vetted address")
        self._target = target
        self._inner = inner if inner is not None else _default_backend()
        self.connected_to: list[str] = []

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,  # noqa: ASYNC109 - httpcore backend signature
        local_address: str | None = None,
        socket_options: Iterable[Any] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        if port != self._target.port or normalize_host(host) != self._target.host:
            raise httpcore.ConnectError("connection target is not the vetted host")
        last: Exception | None = None
        for address in self._target.addresses:
            try:
                stream = await self._inner.connect_tcp(
                    address,
                    port,
                    timeout=timeout,
                    local_address=local_address,
                    socket_options=socket_options,
                )
            except (httpcore.ConnectError, httpcore.ConnectTimeout) as exc:
                last = exc
                continue
            self.connected_to.append(address)
            return stream
        raise last or httpcore.ConnectError("no vetted address accepted the connection")

    async def connect_unix_socket(
        self,
        path: str,
        timeout: float | None = None,  # noqa: ASYNC109 - httpcore backend signature
        socket_options: Iterable[Any] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        raise httpcore.ConnectError("unix sockets are never used")

    async def sleep(self, seconds: float) -> None:
        await self._inner.sleep(seconds)


_CORE_TO_HTTPX: Final[tuple[tuple[type[Exception], type[httpx.TransportError]], ...]] = (
    (httpcore.ConnectTimeout, httpx.ConnectTimeout),
    (httpcore.ReadTimeout, httpx.ReadTimeout),
    (httpcore.WriteTimeout, httpx.WriteTimeout),
    (httpcore.PoolTimeout, httpx.PoolTimeout),
    (httpcore.ConnectError, httpx.ConnectError),
    (httpcore.ReadError, httpx.ReadError),
    (httpcore.WriteError, httpx.WriteError),
    (httpcore.RemoteProtocolError, httpx.RemoteProtocolError),
    (httpcore.LocalProtocolError, httpx.LocalProtocolError),
    (httpcore.UnsupportedProtocol, httpx.UnsupportedProtocol),
)


def _mapped(exc: Exception) -> httpx.TransportError:
    for core_type, httpx_type in _CORE_TO_HTTPX:
        if isinstance(exc, core_type):
            return httpx_type("transport failure")
    return httpx.TransportError("transport failure")


class _CoreStream(httpx.AsyncByteStream):
    def __init__(self, inner: AsyncIterable[bytes]) -> None:
        self._inner = inner

    async def __aiter__(self) -> AsyncIterator[bytes]:
        try:
            async for chunk in self._inner:
                yield chunk
        except (httpcore.TimeoutException, httpcore.NetworkError, httpcore.ProtocolError) as exc:
            raise _mapped(exc) from None

    async def aclose(self) -> None:
        close = getattr(self._inner, "aclose", None)
        if close is not None:
            await close()


class EgressGuardedTransport(httpx.AsyncBaseTransport):
    """See the module docstring. ``resolver`` and ``network_backend`` are injectable for tests."""

    def __init__(
        self,
        allowed_hosts: Sequence[str],
        *,
        resolver: Resolver | None = None,
        network_backend: httpcore.AsyncNetworkBackend | None = None,
        ssl_context: ssl.SSLContext | None = None,
        max_connections: int = 8,
        dns_timeout_seconds: float = 5.0,
    ) -> None:
        self._allowed = tuple(normalize_host(h) for h in allowed_hosts)
        self._resolver: Resolver = resolver if resolver is not None else SystemResolver()
        self._network_backend = network_backend
        self._ssl = ssl_context or httpx.create_ssl_context(verify=True, trust_env=False)
        self._max_connections = max_connections
        self._dns_timeout = dns_timeout_seconds
        self._pools: dict[str, tuple[tuple[str, ...], httpcore.AsyncConnectionPool]] = {}
        self.refusals: list[str] = []
        self._registered = True
        _ACTIVE_HOSTS.update(h for h in set(self._allowed) if h)

    def _refuse(self, reason: str) -> EgressRefusedError:
        self.refusals.append(reason)
        return EgressRefusedError(reason)

    def _check(self, request: httpx.Request) -> str:
        url = request.url
        host = normalize_host(url.host)
        if (
            url.scheme != "https"
            or url.port is not None  # httpx drops the default port, so any port is non-default
            or url.userinfo
            or request.url.fragment
        ):
            raise self._refuse(REFUSED_REQUEST)
        if not host_allowed(host, self._allowed):
            raise self._refuse(REFUSED_HOST)
        return host

    async def _vet(self, host: str) -> VettedTarget:
        try:
            return await vet_target(
                normalize_server_url(f"https://{host}"),
                self._resolver,
                dns_timeout_seconds=self._dns_timeout,
            )
        except NeuroSphereError:
            raise self._refuse(REFUSED_TARGET) from None

    async def _pool(self, target: VettedTarget) -> httpcore.AsyncConnectionPool:
        cached = self._pools.get(target.host)
        if cached is not None and cached[0] == target.addresses:
            return cached[1]
        if cached is not None:
            await cached[1].aclose()
        pool = httpcore.AsyncConnectionPool(
            ssl_context=self._ssl,
            max_connections=self._max_connections,
            max_keepalive_connections=self._max_connections,
            http1=True,
            http2=False,
            retries=0,
            network_backend=PinnedNetworkBackend(target, inner=self._network_backend),
        )
        self._pools[target.host] = (target.addresses, pool)
        return pool

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        host = self._check(request)
        target = await self._vet(host)
        pool = await self._pool(target)
        if not isinstance(request.stream, httpx.AsyncByteStream):
            raise self._refuse(REFUSED_REQUEST)
        core_request = httpcore.Request(
            method=request.method,
            url=httpcore.URL(
                scheme=request.url.raw_scheme,
                host=request.url.raw_host,
                port=request.url.port,
                target=request.url.raw_path,
            ),
            headers=request.headers.raw,
            content=request.stream,
            extensions=request.extensions,
        )
        try:
            response = await pool.handle_async_request(core_request)
        except (httpcore.TimeoutException, httpcore.NetworkError, httpcore.ProtocolError) as exc:
            raise _mapped(exc) from None
        except httpcore.UnsupportedProtocol as exc:
            raise _mapped(exc) from None
        stream = response.stream
        if not isinstance(stream, AsyncIterable):
            raise httpx.RemoteProtocolError("unexpected synchronous response stream")
        out = httpx.Response(
            status_code=response.status,
            headers=response.headers,
            stream=_CoreStream(cast("AsyncIterable[bytes]", stream)),
            extensions=response.extensions,
        )
        if response.status in _REDIRECTS:
            await self._check_redirect(out, host)
        return out

    async def _check_redirect(self, response: httpx.Response, host: str) -> None:
        location = response.headers.get("location")
        if location is None:
            return
        try:
            target = httpx.URL(location)
        except httpx.InvalidURL:
            await response.aclose()
            raise self._refuse(REFUSED_REDIRECT) from None
        if target.is_relative_url:
            return
        if target.scheme != "https" or normalize_host(target.host) != host:
            await response.aclose()
            raise self._refuse(REFUSED_REDIRECT)

    async def aclose(self) -> None:
        if self._registered:
            self._registered = False
            _ACTIVE_HOSTS.subtract(h for h in set(self._allowed) if h)
            for host in [h for h, n in _ACTIVE_HOSTS.items() if n <= 0]:
                del _ACTIVE_HOSTS[host]
        pools = [pool for _, pool in self._pools.values()]
        self._pools.clear()
        for pool in pools:
            await pool.aclose()


def build_http_client(
    allowed_hosts: Sequence[str],
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    timeout_seconds: float = 30.0,
) -> httpx.AsyncClient:
    """The ``RunContext.http`` client: guarded transport, no redirects, no proxy environment."""
    return httpx.AsyncClient(
        transport=transport or EgressGuardedTransport(allowed_hosts),
        timeout=httpx.Timeout(timeout_seconds),
        follow_redirects=False,
        trust_env=False,
    )
