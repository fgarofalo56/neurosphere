"""End-to-end event-to-graph probe (PRP-84 item 4). Plain Python: no locust, no gevent.

MEASURED, never asserted. A probe posts ONE marker telemetry event for a unique probe agent
through a dedicated probe producer, then watches two observation points until a timeout:

* ``catalog_visible``: ``GET /api/v1/catalog/entities/{canonical agent id}`` stops returning 404
  (the projection path: ingest edge -> Event Hubs -> ingestion worker -> catalog discovery draft).
* ``map_delta``: a ``delta`` frame on ``/api/v1/realtime/ws`` carries an ``agent`` node whose id is
  that canonical agent id (the aggregate path: ... -> aggregate rollup -> realtime poll).

Definition (exact): t0 = the instant (injected clock, ``time.monotonic`` in production) immediately
before the marker POST is sent; t1 = the instant the observation point first shows the agent (the
catalog read that returned 200, or the WebSocket frame receipt); latency = t1 - t0, one sample per
(probe, observation point). A point that never shows the agent within ``timeout_seconds`` is
recorded as ``never_arrived`` (None), never as a latency. A slow probe is data, not a failure: no
function here raises for slowness.

Exclusions: browser rendering (the probe stops at the WebSocket frame and the catalog read); the
catalog read is polled every ``catalog_poll_seconds`` so it carries up to one poll interval of
quantisation (the WebSocket point does not); client and server clocks are never compared (one
client clock only).

Probes never delete anything: the discovery draft agents they create are inert ``draft`` entities
and stay in the catalog (the evidence says so). Probe agent ids are unique per probe.

Percentile method (same as ``tests/load/map_freshness``): nearest rank, ``rank = max(1,
ceil(pct / 100 * n))`` over the ascending samples, value = ``samples[rank - 1]``.

Transports are protocols (:class:`EventPoster`, :class:`CatalogReader`, :class:`MapFeed`,
:class:`Clock`) so the logic is testable with fakes; the real httpx/websockets clients sit behind
them. ``websockets`` is not a repo dependency: :class:`WebSocketMapFeed` imports it lazily and the
operator runs the probe with ``uv run --with websockets``.
"""

from __future__ import annotations

import asyncio
import json
import math
import time
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Final, Protocol

from neurosphere_core.agent_identity.keys import derive_agent_id

INGEST_EVENTS_PATH: Final = "/api/v1/ingest/events"
CATALOG_ENTITY_PATH: Final = "/api/v1/catalog/entities/"
REALTIME_WS_PATH: Final = "/api/v1/realtime/ws"
BEARER_SUBPROTOCOL: Final = "ns.bearer"
CLOUDEVENT_CONTENT_TYPE: Final = "application/cloudevents+json"
CLOUDEVENT_TYPE_TELEMETRY: Final = "com.neurosphere.telemetry.v1"
#: The 403 reason the API gives for an entity id it cannot resolve (yet): "not yet visible".
REASON_TARGET_UNRESOLVED: Final = "target_unresolved"
POINT_CATALOG: Final = "catalog_visible"
POINT_MAP: Final = "map_delta"
OBSERVATION_POINTS: Final = (POINT_CATALOG, POINT_MAP)


# -- statistics ---------------------------------------------------------------------------------


def percentile(sorted_values: Sequence[float], pct: float) -> float:
    """Nearest-rank percentile of an ascending, non-empty sequence."""
    rank = max(1, math.ceil(pct / 100.0 * len(sorted_values)))
    return sorted_values[rank - 1]


@dataclass(frozen=True)
class PointStats:
    """Latency statistics of one observation point. Percentiles cover arrived samples only."""

    samples: int
    never_arrived: int
    p50_seconds: float | None
    p95_seconds: float | None
    p99_seconds: float | None
    max_seconds: float | None


def summarize(latencies: Sequence[float | None]) -> PointStats:
    """Stats over per-probe latencies; ``None`` is a probe that never arrived."""
    arrived = sorted(x for x in latencies if x is not None)
    never = len(latencies) - len(arrived)
    if not arrived:
        return PointStats(0, never, None, None, None, None)
    return PointStats(
        samples=len(arrived),
        never_arrived=never,
        p50_seconds=round(percentile(arrived, 50), 4),
        p95_seconds=round(percentile(arrived, 95), 4),
        p99_seconds=round(percentile(arrived, 99), 4),
        max_seconds=round(arrived[-1], 4),
    )


def p95_with_never_arrived(latencies: Sequence[float | None]) -> float | None:
    """Nearest-rank p95 where a never-arrived probe counts as infinitely late (inf), or None
    when there are no probes. ``meets_target`` is derived from this so lost probes cannot hide."""
    if not latencies:
        return None
    ordered = sorted(math.inf if x is None else x for x in latencies)
    return percentile(ordered, 95)


# -- injectable seams ---------------------------------------------------------------------------


class Clock(Protocol):
    def now(self) -> float: ...

    async def sleep(self, seconds: float) -> None: ...


class EventPoster(Protocol):
    async def post(self, body: bytes, content_type: str) -> int:
        """POST one ingest request; return the HTTP status (202 is accepted)."""
        ...


class CatalogDeniedError(Exception):
    """The catalog refused the reader (401, or a 403 whose reason is not ``target_unresolved``).

    A real permission problem, not "not yet visible". Carries the status and reason only.
    """

    def __init__(self, status: int, reason: str) -> None:
        super().__init__(f"catalog read refused: {status} {reason}")
        self.status = status
        self.reason = reason


class CatalogReader(Protocol):
    async def entity_visible(self, entity_id: str) -> bool:
        """True once the catalog entity answers 200; False for 404 or a 403 ``target_unresolved``.

        Any other refusal raises :class:`CatalogDeniedError`; other errors raise.
        """
        ...


class MapFeed(Protocol):
    def first_seen(self, agent_id: str) -> float | None:
        """Clock time (same clock as the probe) the agent first appeared in a delta, or None."""
        ...


class RealClock:
    def now(self) -> float:
        return time.monotonic()

    async def sleep(self, seconds: float) -> None:
        await asyncio.sleep(seconds)


# -- the probe ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class ProbeTarget:
    """Identity of the dedicated probe producer's registration (no secret here)."""

    cloud: str
    customer_id: str
    source_id: str
    domain_id: str
    producer_id: str


@dataclass(frozen=True)
class ProbeConfig:
    timeout_seconds: float = 30.0
    catalog_poll_seconds: float = 0.25
    map_poll_seconds: float = 0.05
    #: Stop reading the catalog for a probe after this many real denials in a row.
    max_consecutive_denials: int = 3


@dataclass(frozen=True)
class ProbeSample:
    probe_id: str
    external_agent_id: str
    agent_id: str
    post_status: int | None
    post_error: str | None
    catalog_seconds: float | None
    map_seconds: float | None
    catalog_errors: int = 0
    #: Real catalog denials (not "not yet visible") by reason, e.g. ``{"permission_missing": 3}``.
    catalog_denials: dict[str, int] = field(default_factory=dict)
    #: Set when the probe gave up on the catalog after consecutive real denials.
    catalog_aborted: bool = False


def new_external_agent_id(run_id: str, ordinal: int) -> str:
    """Unique per probe and already in slug form (so the derived canonical id keeps it as is)."""
    return f"probe-{run_id}-{ordinal:05d}-{uuid.uuid4().hex[:8]}"


def marker_event(target: ProbeTarget, external_agent_id: str, now: datetime) -> bytes:
    """One CloudEvents-structured telemetry marker event (synthetic, no content)."""
    event_id = f"evt-{uuid.uuid4().hex}"
    data: dict[str, Any] = {
        "schema_version": "1.0.0",
        "event_id": event_id,
        "event_time": now.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z",
        "cloud": target.cloud,
        "customer_id": target.customer_id,
        "source_id": target.source_id,
        "domain_id": target.domain_id,
        "external_agent_id": external_agent_id,
        "span_kind": "model_call",
        "environment": "sandbox",
        "outcome": "success",
        "request_id": f"req-{uuid.uuid4().hex[:12]}",
        "provider": "azure_openai",
        "model": "synthetic-model",
        "duration_ms": 100,
        "token_breakdown": {"input": 10, "output": 5},
    }
    doc = {
        "specversion": "1.0",
        "id": event_id,
        "source": "urn:neurosphere:ingest-e2e-probe",
        "type": CLOUDEVENT_TYPE_TELEMETRY,
        "data": data,
    }
    return json.dumps(doc).encode("utf-8")


async def run_probe(
    target: ProbeTarget,
    external_agent_id: str,
    *,
    poster: EventPoster,
    catalog: CatalogReader,
    feed: MapFeed,
    clock: Clock,
    config: ProbeConfig,
    probe_id: str | None = None,
) -> ProbeSample:
    """Post one marker event and observe both points until each arrives or the timeout passes."""
    agent_id = derive_agent_id(
        target.cloud, target.customer_id, target.source_id, external_agent_id
    )
    pid = probe_id or external_agent_id
    body = marker_event(target, external_agent_id, datetime.now(UTC))
    t0 = clock.now()
    try:
        status = await poster.post(body, CLOUDEVENT_CONTENT_TYPE)
    except Exception as exc:  # recorded as data: a probe never fails the run
        return ProbeSample(pid, external_agent_id, agent_id, None, type(exc).__name__, None, None)
    if status != 202:
        return ProbeSample(pid, external_agent_id, agent_id, status, None, None, None)

    catalog_seconds: float | None = None
    map_seconds: float | None = None
    catalog_errors = 0
    denials: dict[str, int] = {}
    consecutive_denials = 0
    aborted = False
    next_catalog = t0
    while True:
        now = clock.now()
        if map_seconds is None:
            seen = feed.first_seen(agent_id)
            if seen is not None and seen - t0 <= config.timeout_seconds:
                map_seconds = max(0.0, seen - t0)
        if catalog_seconds is None and not aborted and now >= next_catalog:
            try:
                if await catalog.entity_visible(agent_id):
                    catalog_seconds = max(0.0, clock.now() - t0)
                consecutive_denials = 0
            except CatalogDeniedError as denied:
                denials[denied.reason] = denials.get(denied.reason, 0) + 1
                consecutive_denials += 1
                # a real refusal will not clear by waiting: fail fast instead of polling on
                aborted = consecutive_denials >= config.max_consecutive_denials
            except Exception:
                catalog_errors += 1  # transient read failure: keep polling until the timeout
                consecutive_denials = 0
            next_catalog = clock.now() + config.catalog_poll_seconds
        if aborted and map_seconds is not None:
            break
        if catalog_seconds is not None and map_seconds is not None:
            break
        if clock.now() - t0 >= config.timeout_seconds:
            break
        await clock.sleep(config.map_poll_seconds)
    if catalog_seconds is not None and catalog_seconds > config.timeout_seconds:
        catalog_seconds = None  # arrived only after the window closed: not counted as arrived
    return ProbeSample(
        pid,
        external_agent_id,
        agent_id,
        status,
        None,
        catalog_seconds,
        map_seconds,
        catalog_errors,
        denials,
        aborted,
    )


# -- real transports (behind the protocols) -----------------------------------------------------


@dataclass
class HttpxEventPoster:
    """POST to the ingest edge as the dedicated probe producer (``Bearer <id>.<secret>``)."""

    base_url: str
    authorization: str = field(repr=False)
    timeout_seconds: float = 10.0

    async def post(self, body: bytes, content_type: str) -> int:
        import httpx

        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            response = await client.post(
                self.base_url.rstrip("/") + INGEST_EVENTS_PATH,
                content=body,
                headers={"content-type": content_type, "authorization": self.authorization},
            )
        return response.status_code


def _denial_reason(response: Any) -> str:
    """The ``reason`` of an error body, or ``unknown`` when there is none."""
    try:
        body = response.json()
    except ValueError:
        return "unknown"
    reason = body.get("reason") if isinstance(body, dict) else None
    return reason if isinstance(reason, str) and reason else "unknown"


@dataclass
class HttpxCatalogReader:
    """Read the catalog entity route with a reader token (``data.read``).

    404 and a 403 with reason ``target_unresolved`` mean "not yet visible"; any other 401/403 raises
    :class:`CatalogDeniedError`.
    """

    base_url: str
    bearer_token: str = field(repr=False)
    timeout_seconds: float = 10.0

    async def entity_visible(self, entity_id: str) -> bool:
        import httpx

        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            response = await client.get(
                self.base_url.rstrip("/") + CATALOG_ENTITY_PATH + entity_id,
                headers={"authorization": f"Bearer {self.bearer_token}"},
            )
        if response.status_code == 404:
            return False
        reason = _denial_reason(response)
        if response.status_code == 403 and reason == REASON_TARGET_UNRESOLVED:
            return False  # the API answers 403 for an id it cannot resolve yet
        if response.status_code in (401, 403):
            raise CatalogDeniedError(response.status_code, reason)
        response.raise_for_status()
        return True


class WebSocketMapFeed:
    """One map WebSocket subscribed to the probe domain; records first sight of each agent node.

    Use as ``async with WebSocketMapFeed(...) as feed``. Needs the ``websockets`` package
    (imported lazily; not a repo dependency).
    """

    def __init__(
        self,
        ws_url: str,
        bearer_token: str,
        domain_id: str,
        *,
        clock: Clock | None = None,
    ) -> None:
        self._url = ws_url.rstrip("/") + REALTIME_WS_PATH
        self._token = bearer_token
        self._domain_id = domain_id
        self._clock: Clock = clock or RealClock()
        self._seen: dict[str, float] = {}
        self._task: asyncio.Task[None] | None = None
        self.failure: str | None = None
        self.connected = asyncio.Event()

    def first_seen(self, agent_id: str) -> float | None:
        return self._seen.get(agent_id)

    def observe(self, message: dict[str, Any]) -> None:
        """Record agent nodes of a ``delta`` frame for the subscribed domain."""
        if message.get("type") != "delta" or message.get("domain_id") != self._domain_id:
            return
        received = self._clock.now()
        for node in message.get("nodes", ()):
            if node.get("kind") == "agent" and isinstance(node.get("id"), str):
                self._seen.setdefault(node["id"], received)

    async def _run(self) -> None:
        import websockets
        from websockets.typing import Subprotocol

        protocols = [Subprotocol(BEARER_SUBPROTOCOL), Subprotocol(self._token)]
        try:
            async with websockets.connect(self._url, subprotocols=protocols) as ws:
                await ws.send(json.dumps({"type": "subscribe", "domain_id": self._domain_id}))
                self.connected.set()
                async for raw in ws:
                    self.observe(json.loads(raw))
        except Exception as exc:  # recorded; probes then report never_arrived for this point
            self.failure = type(exc).__name__
            self.connected.set()

    async def __aenter__(self) -> WebSocketMapFeed:
        self._task = asyncio.create_task(self._run())
        await self.connected.wait()
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
