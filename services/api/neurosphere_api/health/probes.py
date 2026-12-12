"""Dependency probes for ``/readyz``.

Probes are plain async TCP/HTTP checks; they never construct Azure SDK clients and carry no
credentials. The PRP-05 item 6 clients can later be swapped in behind :class:`DependencyProbe`.

Environment variables (no secrets belong here):

* ``NS_ENV``                       ``local`` (or unset) selects the emulator defaults below
* ``NS_PROBE_COSMOS_URL``          local default ``http://localhost:8081/``
* ``NS_PROBE_EVENTHUBS_HOSTPORT``  local default ``localhost:5672`` (AMQP)
* ``NS_PROBE_BLOB_HOSTPORT``       local default ``localhost:10000`` (Azurite blob)
* ``NS_PROBE_TIMEOUT_SECONDS``     default ``2.0``

Emulator defaults apply only when ``NS_ENV`` (stripped, lower-cased) is ``local``. An UNSET
``NS_ENV`` is treated as local (a set-but-blank value is not, fail closed): the rest of the API
treats a missing ``NS_ENV`` as the developer/test environment and the existing suites call
``probes_from_env({})``. Hosted
deployments always set ``NS_ENV`` to something else, so a hosted probe whose variable is unset
or blank never falls back to localhost: it reports ``probe_unconfigured`` without opening a
connection, and ``/readyz`` stays not ready (503).

Reason codes are an enumerated set. Nothing about the failing exception (message, host, URL)
ever leaves this module, so response bodies cannot leak connection details.
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping, Sequence
from typing import Literal, Protocol, runtime_checkable

import httpx
from neurosphere_core.platform._names import DeploymentTarget

ReasonCode = Literal["ok", "timeout", "connection_refused", "unavailable", "probe_unconfigured"]

DEFAULT_PROBE_TIMEOUT_SECONDS = 2.0
DEFAULT_COSMOS_URL = "http://localhost:8081/"
DEFAULT_EVENTHUBS_HOSTPORT = "localhost:5672"
DEFAULT_BLOB_HOSTPORT = "localhost:10000"


@runtime_checkable
class DependencyProbe(Protocol):
    """A named dependency check. ``check`` returns a reason code or raises (treated as failure)."""

    name: str

    async def check(self) -> ReasonCode:
        """Probe the dependency once and return its reason code."""
        raise NotImplementedError


def classify(exc: BaseException) -> ReasonCode:
    """Map any failure to an enumerated reason code, discarding the exception details."""
    seen: BaseException | None = exc
    depth = 0
    while seen is not None and depth < 5:
        if isinstance(seen, TimeoutError | httpx.TimeoutException):
            return "timeout"
        if isinstance(seen, ConnectionRefusedError):
            return "connection_refused"
        seen = seen.__cause__ or seen.__context__
        depth += 1
    return "unavailable"


def _split_hostport(value: str) -> tuple[str, int]:
    host, sep, port = value.strip().rpartition(":")
    if not sep or not host or not port.isdigit():
        raise ValueError("expected HOST:PORT")
    return host, int(port)


class TcpProbe:
    """Succeeds when a TCP connection to ``hostport`` can be opened."""

    def __init__(self, name: str, hostport: str) -> None:
        self.name = name
        self._host, self._port = _split_hostport(hostport)

    async def check(self) -> ReasonCode:
        _reader, writer = await asyncio.open_connection(self._host, self._port)
        writer.close()
        try:
            await writer.wait_closed()
        except OSError:
            pass  # the connect already proved reachability
        return "ok"


class HttpProbe:
    """Succeeds on any HTTP response below 500 from a GET of ``url``."""

    def __init__(self, name: str, url: str, *, timeout: float) -> None:
        self.name = name
        self._url = url
        self._timeout = timeout

    async def check(self) -> ReasonCode:
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            response = await client.get(self._url)
        return "ok" if response.status_code < 500 else "unavailable"


def timeout_from_env(environ: Mapping[str, str]) -> float:
    raw = environ.get("NS_PROBE_TIMEOUT_SECONDS")
    if raw is None:
        return DEFAULT_PROBE_TIMEOUT_SECONDS
    try:
        value = float(raw)
    except ValueError:
        return DEFAULT_PROBE_TIMEOUT_SECONDS
    return value if 0 < value <= 60 else DEFAULT_PROBE_TIMEOUT_SECONDS


class UnconfiguredProbe:
    """A hosted probe with no target; reports ``probe_unconfigured`` and connects nowhere."""

    def __init__(self, name: str) -> None:
        self.name = name

    async def check(self) -> ReasonCode:
        return "probe_unconfigured"


def _is_local(environ: Mapping[str, str]) -> bool:
    value = environ.get("NS_ENV")
    return value is None or value.strip().lower() == "local"


def probes_from_env(environ: Mapping[str, str]) -> tuple[DependencyProbe, ...]:
    timeout = timeout_from_env(environ)
    local = _is_local(environ)

    def value(key: str, default: str) -> str | None:
        raw = environ.get(key)
        if local:
            return raw if raw is not None else default
        return raw if raw is not None and raw.strip() else None

    cosmos = value("NS_PROBE_COSMOS_URL", DEFAULT_COSMOS_URL)
    eventhubs = value("NS_PROBE_EVENTHUBS_HOSTPORT", DEFAULT_EVENTHUBS_HOSTPORT)
    blob = value("NS_PROBE_BLOB_HOSTPORT", DEFAULT_BLOB_HOSTPORT)
    return (
        HttpProbe("cosmos", cosmos, timeout=timeout) if cosmos else UnconfiguredProbe("cosmos"),
        TcpProbe("eventhubs", eventhubs) if eventhubs else UnconfiguredProbe("eventhubs"),
        TcpProbe("blob", blob) if blob else UnconfiguredProbe("blob"),
    )


def probes_for_platform(
    platform: DeploymentTarget, environ: Mapping[str, str]
) -> tuple[DependencyProbe, ...]:
    """The environment probes of the active platform (PRP-87).

    Azure keeps :func:`probes_from_env` unchanged (``NS_PROBE_*`` names and defaults). Every other
    platform returns no environment probes: the Cosmos, Event Hubs and Azurite probes would
    report a dependency the platform does not have. Its own probes arrive with its backend
    package; until then readiness is decided by the component registry alone.
    """
    if platform is DeploymentTarget.AZURE:
        return probes_from_env(environ)
    return ()


async def _run_one(probe: DependencyProbe, limit_seconds: float) -> tuple[str, ReasonCode]:
    try:
        async with asyncio.timeout(limit_seconds):
            result = await probe.check()
    except Exception as exc:
        return probe.name, classify(exc)
    # Fail closed: only "ok" and the explicit "probe_unconfigured" survive; anything else is
    # unavailable. "probe_unconfigured" still counts as not ready (readiness requires all "ok").
    if result in ("ok", "probe_unconfigured"):
        return probe.name, result
    return probe.name, "unavailable"


async def run_probes(
    probes: Sequence[DependencyProbe], limit_seconds: float
) -> dict[str, ReasonCode]:
    """Run all probes concurrently; an empty probe set is not ready (fail closed)."""
    if not probes:
        return {"probes": "unavailable"}
    results = await asyncio.gather(*(_run_one(p, limit_seconds) for p in probes))
    return dict(results)
