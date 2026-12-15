"""``GatewayPoller``: one tick polls every registered gateway's Log Analytics workspace.

Per gateway: build the connector for the gateway's cloud, compute the window from the stored
``poll_watermark`` (or the first-poll lookback), query ``APIM_GATEWAY`` and ``APIM_MCP``, map rows
to ``TelemetryEvent``s (gateway rows emit no ``CostRecord``: they carry no price, PRP-33 D2) and
post them to the ingest API as CloudEvents under the ``apim-gateway-poll`` producer. The connector
only returns records for slices every source answered (a truncated or throttled slice is held
back; a mid-poll 429 returns the completed slices flagged ``rate_limited``), so the watermark
advances to its ``next_watermark`` and a partial slice is simply re-polled on the next tick.
Replays are safe: the ingestion pipeline dedupes on ``(customer_id, source_id, event_id)``.

Nothing raises out of :meth:`GatewayPoller.tick` for an upstream failure (ARM/Log Analytics 429,
ingest 5xx, a bad row): the outcome is recorded as ``poll_status`` on the registration and the
next tick tries again. Only store outages propagate (the supervisor restarts the role).

Gateway content capture (PRP-111)
---------------------------------
Off unless ``NS_GATEWAY_POLL_CAPTURE_ENABLED`` is true; then nothing below happens and no scope
request or content query is made. When it is on, for each Commercial gateway whose window returned
gateway rows:

1. Ask the edge (``/ingest/capture-scope``) whether an approved capture policy covers this source
   and domain. No, no answer or a malformed answer: telemetry only. The answer is asked again when
   its lifetime ends during step 4.
2. Read the authorised message columns for exactly the window the gateway query completed. A failed
   or partial read costs content only.
3. Post the events that have no content, in batches as always. If that fails the window is held and
   no content has been sent.
4. Post each event that has content once, with its content (``/ingest/interactions``), never
   retried. Credentials are redacted first. Duplicate rows of one request (the LLM log has a row
   per message chunk) are replays of that event and are not sent beside it: an event without
   content that arrived first would win the dedupe.
5. Post the events whose content could not be sent (redaction failed, post refused, paced out) as
   plain telemetry. Only a failure here holds the window.

Rate limit. Content posts share the producer's token bucket at the edge (20 requests per second,
burst 40 by default) with the telemetry batches. So that a window of any size makes progress:

- content posts are paced at ``capture_posts_per_second`` (default 10) across the whole tick;
- the first 429 on a content post stops content for the rest of the tick (every gateway), and
  the remaining exchanges go as metadata only;
- content stops at ``capture_tick_deadline_seconds`` (default 120) after the tick started, and
  one content post is abandoned after ``capture_post_timeout_seconds`` (default 10), so neither a
  large backlog nor one hanging request starves the gateways polled after it;
- with capture on, a telemetry batch refused with 429 waits its ``Retry-After`` (clamped to
  ``RETRY_AFTER_MAX_SECONDS``, one second when absent) and is sent again at most
  ``TELEMETRY_RETRIES`` times. Past that bound the window is held like any other failed telemetry
  post. With capture off there is no pacing and no retry, exactly as before PRP-111.

Each exchange that went as metadata only is counted by reason (``metadata_only_rate_limited``,
``metadata_only_stopped``, ``metadata_only_deadline``) in the tick's count-only log line.

A content post that ends in a network error or timeout (``content_post_ambiguous``) may have been
stored by the edge. Its event is still sent as metadata only, so telemetry is never lost; the
pipeline keeps whichever copy of the event lands first, so the event is stored once, with or
without its content.

Window edges. The content read covers exactly the polled window, but one exchange's LLM log rows
(one per message chunk) need not share its gateway row's time, so a chunk of an exchange near
either end of the window can lie outside it and the message reads as complete when it is not. An
exchange whose gateway row is within ``capture_edge_margin_seconds`` (default 60) of the start or
the end is therefore sent with every part flagged truncated, which makes both this worker and the
edge drop the last ``TRUNCATION_GUARD_CHARS`` characters. This is a heuristic, not a guarantee:
the poller cannot see the chunk times, so a streamed exchange that outlasts the margin can still be
cut without the flag.

Content is posted at most once per event while this worker runs. The poller remembers the
``(gateway id, event id)`` of every content post the edge accepted with a 202, and also of every
post that ended in a timeout or network error (the edge may have stored it: never post content
twice). A window that is held in step 3 or 5, or whose watermark could not be stored, is polled
again; a remembered event is then sent as telemetry without content and counted as
``content_already_accepted``. The memory holds ids and event times only, never content; it is
capped at ``ACCEPTED_CONTENT_CAP`` entries (oldest evicted first), and a gateway's entries are
dropped once its watermark has passed them. Limit: it is lost on a worker restart, and an evicted
entry is forgotten, so a held window re-read after either can capture an exchange a second time
(interaction ids are minted at the edge). Follow-up: keep the accepted ids on the gateway
registration for a durable guard. With capture off nothing is remembered. Content lives in local
variables only and is logged as counts.
"""

from __future__ import annotations

import asyncio
import dataclasses
import logging
import math
import time
from collections import OrderedDict
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Final, Literal, Protocol

import httpx
from neurosphere_connector_azure_monitor import (
    AzureMonitorConnector,
    CaptureAuthorization,
    CostCenterIndex,
    GatewayContent,
    GatewayContentResult,
    ManagedIdentityTokenProvider,
    MonitorSource,
    PollBounds,
    PollResult,
    SourceKind,
    cost_center_tags,
    map_gateway_row,
    map_mcp_row,
)
from neurosphere_contracts.telemetry.v1.telemetry_event import TelemetryEvent
from neurosphere_core.cloud.profile import CloudName
from neurosphere_core.errors import NeuroSphereError, RateLimitedError, StaleVersionError
from neurosphere_core.gateway.models import GatewayRegistration, PollAttribution
from neurosphere_core.gateway.store import GatewayStore
from neurosphere_core.payload import CLOUDEVENT_TYPE_TELEMETRY

from neurosphere_workers.ingestion.gateway_poll.capture import (
    REASON_GOVERNMENT_UNVERIFIED,
    CaptureScope,
    CaptureTally,
    GatewayContentPort,
    content_envelope,
    scope_from_answer,
)
from neurosphere_workers.ingestion.gateway_poll.settings import GatewayPollSettings

__all__ = [
    "ACCEPTED_CONTENT_CAP",
    "COST_CENTER_EXTENSION",
    "RETRY_AFTER_MAX_SECONDS",
    "STATUS_CLOUD_MISMATCH",
    "STATUS_INGEST_FAILED",
    "STATUS_OK",
    "STATUS_PARTIAL",
    "STATUS_RATE_LIMITED",
    "STATUS_REFUSED_GOVERNMENT",
    "STATUS_STALLED",
    "TELEMETRY_RETRIES",
    "AcceptedContent",
    "ConnectorFactory",
    "GatewayPoller",
    "IngestClient",
    "IngestPostError",
    "InteractionPost",
    "MonitorPort",
    "default_connector_factory",
]

logger = logging.getLogger("neurosphere.workers.gateway_poll")

STATUS_OK: Final = "ok"
STATUS_PARTIAL: Final = "partial"
STATUS_RATE_LIMITED: Final = "rate_limited"
#: A slice is still truncated at the connector's minimum slice length: the watermark is held at
#: its start and no retry can pass it without a source-side change (a partial that never heals).
STATUS_STALLED: Final = "stalled"
STATUS_REFUSED_GOVERNMENT: Final = "refused_government_unverified"
STATUS_CLOUD_MISMATCH: Final = "cloud_mismatch"
STATUS_INGEST_FAILED: Final = "ingest_failed"
_INGEST_PATH: Final = "/api/v1/ingest/events"
_CAPTURE_SCOPE_PATH: Final = "/api/v1/ingest/capture-scope"
_INTERACTIONS_PATH: Final = "/api/v1/ingest/interactions"
_BATCH_MEDIA_TYPE: Final = "application/cloudevents-batch+json"
#: CloudEvents extension attribute carrying the attributed grant cost center (lowercase a-z0-9).
#: TelemetryEvent has no tags field (contract change is out of scope), so the cost center rides the
#: envelope; it is omitted, never invented, when no valid cost center was attributed.
COST_CENTER_EXTENSION: Final = "nscostcenter"
_SLICE: Final = timedelta(minutes=15)
_PAGE_SIZE: Final = 100
#: With capture on, a telemetry post refused with 429 is sent again at most this many times...
TELEMETRY_RETRIES: Final = 3
#: ...after waiting its ``Retry-After``, clamped to this many seconds (one second when absent).
RETRY_AFTER_MAX_SECONDS: Final = 5.0
_DEFAULT_RETRY_AFTER: Final = 1.0
#: At most this many accepted content events are remembered per worker; the oldest go first.
ACCEPTED_CONTENT_CAP: Final = 50_000


class MonitorPort(Protocol):
    """What the poller needs from the Azure Monitor connector (a fake in tests)."""

    async def poll(
        self, sources: Sequence[MonitorSource], *, watermark: datetime | None = None
    ) -> PollResult: ...

    async def close(self) -> None: ...


ConnectorFactory = Callable[[str, PollBounds], MonitorPort]
"""``(cloud, bounds) -> connector``. The Government opt-in is checked before this is called."""


class _OwnedConnector:
    """The real connector plus the managed-identity credential it was given."""

    def __init__(self, cloud: CloudName, bounds: PollBounds, allow_government: bool) -> None:
        self._tokens = ManagedIdentityTokenProvider(cloud)
        self._connector = AzureMonitorConnector(
            token_provider=self._tokens,
            cloud=cloud,
            allow_unverified_government=allow_government,
            bounds=bounds,
        )

    async def poll(
        self, sources: Sequence[MonitorSource], *, watermark: datetime | None = None
    ) -> PollResult:
        return await self._connector.poll(sources, watermark=watermark)

    async def read_gateway_content(
        self,
        workspace_id: str,
        authorization: CaptureAuthorization,
        *,
        start: datetime,
        end: datetime,
    ) -> GatewayContentResult:
        return await self._connector.read_gateway_content(
            workspace_id, authorization, start=start, end=end
        )

    async def close(self) -> None:
        await self._connector.close()
        await self._tokens.aclose()


def default_connector_factory(allow_unverified_government: bool) -> ConnectorFactory:
    def make(cloud: str, bounds: PollBounds) -> MonitorPort:
        return _OwnedConnector(CloudName(cloud), bounds, allow_unverified_government)

    return make


class IngestPostError(Exception):
    """The ingest API did not accept a batch. Carries the status and, for a 429, the parsed
    ``Retry-After`` seconds; never a header or the body."""

    def __init__(self, status: int | None, *, retry_after: float | None = None) -> None:
        super().__init__(f"ingest_post_failed:{status}")
        self.status = status
        self.retry_after = retry_after


def _retry_after(response: httpx.Response) -> float | None:
    """``Retry-After`` in seconds; ``None`` when absent, an HTTP date or not a finite number."""
    try:
        seconds = float(response.headers.get("retry-after", ""))
    except ValueError:
        return None
    return seconds if math.isfinite(seconds) and seconds >= 0 else None


@dataclass(frozen=True, slots=True)
class InteractionPost:
    """How one content post ended. Holds no request, header or body, so no content."""

    #: The edge's ``capture`` word (``unknown`` when unreadable); set only when accepted.
    capture: str | None = None
    #: The refusal status, when the edge answered with anything but 202.
    status: int | None = None
    #: A network error or timeout: the edge may have accepted the content or not.
    ambiguous: bool = False


class IngestClient:
    """Posts to the ingest API as one registered producer."""

    def __init__(
        self, client: httpx.AsyncClient, *, base_url: str, producer_id: str, secret: str
    ) -> None:
        self._client = client
        base = base_url.rstrip("/")
        self._url = base + _INGEST_PATH
        self._scope_url = base + _CAPTURE_SCOPE_PATH
        self._interactions_url = base + _INTERACTIONS_PATH
        self._authorization = f"Bearer {producer_id}.{secret}"

    async def post(self, events: Sequence[Mapping[str, Any]]) -> int:
        """Post one batch; the number of events the API accepted. Raises ``IngestPostError``."""
        try:
            response = await self._client.post(
                self._url,
                json=list(events),
                headers={
                    "Authorization": self._authorization,
                    "Content-Type": _BATCH_MEDIA_TYPE,
                },
            )
        except httpx.HTTPError:
            raise IngestPostError(None) from None
        if response.status_code != 202:
            wait = _retry_after(response) if response.status_code == 429 else None
            raise IngestPostError(response.status_code, retry_after=wait)
        try:
            body = response.json()
            accepted = int(body.get("accepted", 0))
            rejected = len(body.get("rejected", []))
        except (ValueError, AttributeError, TypeError):
            return len(events)
        if rejected:
            logger.warning(
                "ingest rejected polled events",
                extra={"event": "gateway_poll.rejected", "rejected": rejected},
            )
        return accepted

    async def capture_scope(self, *, domain_id: str, source_id: str) -> Mapping[str, Any] | None:
        """The edge's capture-scope answer, unchecked; ``None`` when there is none."""
        try:
            response = await self._client.post(
                self._scope_url,
                json={"domain_id": domain_id, "source_id": source_id},
                headers={"Authorization": self._authorization},
            )
            answer = response.json() if response.status_code == 200 else None
        except (httpx.HTTPError, ValueError):
            return None
        return answer if isinstance(answer, dict) else None

    async def post_interaction(
        self, event: Mapping[str, Any], content: Mapping[str, Any]
    ) -> InteractionPost:
        """Post one event with its content, once. The caller bounds it with ``asyncio.timeout``.

        Returns instead of raising: an ``httpx`` error keeps the request, and so the content.
        """
        try:
            response = await self._client.post(
                self._interactions_url,
                json={"event": event, "content": content},
                headers={"Authorization": self._authorization},
            )
        except Exception:  # whatever it is, it may hold the content
            return InteractionPost(ambiguous=True)
        if response.status_code != 202:
            return InteractionPost(status=response.status_code)
        try:
            return InteractionPost(capture=str(response.json()["capture"]))
        except (ValueError, KeyError, TypeError):
            return InteractionPost(capture="unknown")


@dataclass(frozen=True, slots=True)
class _Outcome:
    status: str
    watermark: datetime | None = None
    freshness_seconds: int | None = None
    coverage: float | None = None
    attribution: PollAttribution | None = None


#: Why an exchange with content went as metadata only without a content post.
_Blocked = Literal["stopped", "deadline"]


class _ContentBudget:
    """Pacing, the 429 stop and the deadline for the content posts of one tick (all gateways)."""

    def __init__(
        self,
        settings: GatewayPollSettings,
        monotonic: Callable[[], float],
        sleep: Callable[[float], Awaitable[None]],
    ) -> None:
        self._interval = 1.0 / settings.capture_posts_per_second
        self._monotonic = monotonic
        self._sleep = sleep
        self._deadline = monotonic() + settings.capture_tick_deadline_seconds
        self._next: float | None = None
        #: Set at the first 429 on a content post: no more content this tick.
        self.stopped = False

    def blocked(self) -> _Blocked | None:
        """Why no content post may go any more this tick, without waiting."""
        if self.stopped:
            return "stopped"
        if self._monotonic() >= self._deadline:
            return "deadline"
        return None

    async def slot(self) -> _Blocked | None:
        """Wait for the next paced slot; why not, when that slot is past the deadline."""
        blocked = self.blocked()
        if blocked is not None:
            return blocked
        now = self._monotonic()
        at = now if self._next is None else max(now, self._next)
        if at >= self._deadline:
            return "deadline"
        if at > now:
            await self._sleep(at - now)
        self._next = at + self._interval
        return None


class AcceptedContent:
    """Ids of the content events the edge accepted, or may have (a timeout or network error).

    Keyed by ``(gateway id, event id)`` with the event's time; never any content. Bounded at
    ``cap`` entries, oldest evicted first, and a gateway's entries are forgotten once its watermark
    has passed them, since that part of the window can no longer be re-read. In memory only: lost
    on a worker restart.
    """

    def __init__(self, cap: int = ACCEPTED_CONTENT_CAP) -> None:
        self._cap = cap
        self._seen: OrderedDict[tuple[str, str], datetime | None] = OrderedDict()

    def __len__(self) -> int:
        return len(self._seen)

    def has(self, gateway_id: str, event_id: str) -> bool:
        return (gateway_id, event_id) in self._seen

    def add(self, gateway_id: str, event_id: str, at: datetime | None) -> None:
        key = (gateway_id, event_id)
        self._seen[key] = at
        self._seen.move_to_end(key)
        while len(self._seen) > self._cap:
            self._seen.popitem(last=False)

    def forget_before(self, gateway_id: str, watermark: datetime) -> None:
        """Drop the gateway's entries older than ``watermark``; an untimed one waits for the cap."""
        stale = [
            key
            for key, at in self._seen.items()
            if key[0] == gateway_id and at is not None and at < watermark
        ]
        for key in stale:
            del self._seen[key]


def _telemetry_wait(retry_after: float | None) -> float:
    return min(
        RETRY_AFTER_MAX_SECONDS, _DEFAULT_RETRY_AFTER if retry_after is None else retry_after
    )


def _event_time(data: Mapping[str, Any]) -> datetime | None:
    """The event's time; ``None`` when missing, unreadable or without a timezone."""
    try:
        at = datetime.fromisoformat(str(data["event_time"]))
    except (KeyError, ValueError):
        return None
    return None if at.tzinfo is None else at


def _near_edge(data: Mapping[str, Any], start: datetime, end: datetime, margin: timedelta) -> bool:
    """True when the event lies within ``margin`` of either end of the window (or its time is
    unreadable), so a chunk of its message may lie outside the window the content read covered."""
    at = _event_time(data)
    if at is None:
        return True
    return at - start < margin or end - at < margin


def _cloud_event(event: TelemetryEvent, cost_center: str | None = None) -> dict[str, Any]:
    data = event.model_dump(mode="json", exclude_none=True)
    envelope: dict[str, Any] = {
        "specversion": "1.0",
        "id": data["event_id"],
        "source": "neurosphere/gateway-poll",
        "type": CLOUDEVENT_TYPE_TELEMETRY,
        "datacontenttype": "application/json",
        "data": data,
    }
    if cost_center is not None:
        envelope[COST_CENTER_EXTENSION] = cost_center
    return envelope


class GatewayPoller:
    def __init__(
        self,
        *,
        store: GatewayStore,
        ingest: IngestClient,
        settings: GatewayPollSettings,
        customer_id: str,
        domain_ids: Sequence[str],
        cloud: str,
        connector_factory: ConnectorFactory,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        metrics_app_id: str | None = None,
        monotonic: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        # Pacing, deadline and Retry-After waits (capture on only) use these two, so a test can
        # share one fake clock between them and the edge's limiter and never sleep.
        self._monotonic = monotonic
        self._sleep = sleep
        # Application Insights app id holding the ``llm-emit-token-metric`` customMetrics. Optional:
        # without it gateway events carry no cost center.
        self._metrics_app_id = metrics_app_id
        self._store = store
        self._ingest = ingest
        self._settings = settings
        self._customer_id = customer_id
        self._domain_ids = tuple(domain_ids)
        self._cloud = cloud
        self._factory = connector_factory
        self._clock = clock
        #: Content already accepted by the edge, so a re-read of a held window never re-posts it.
        self._accepted = AcceptedContent()

    @property
    def accepted_content(self) -> AcceptedContent:
        """Ids of the content events the edge accepted (or may have); for inspection."""
        return self._accepted

    async def tick(self) -> None:
        tally = CaptureTally()
        budget = _ContentBudget(self._settings, self._monotonic, self._sleep)
        try:
            for domain_id in self._domain_ids:
                for gateway in await self._registrations(domain_id):
                    if gateway.workspace_id is None:
                        continue  # no Log Analytics workspace discovered for this gateway yet
                    await self._poll_one(gateway, tally, budget)
        finally:
            if self._settings.capture_enabled:
                _log_capture(tally)

    async def _registrations(self, domain_id: str) -> list[GatewayRegistration]:
        found: list[GatewayRegistration] = []
        cursor: str | None = None
        while True:
            page = await self._store.list(
                self._customer_id, domain_id, cursor=cursor, limit=_PAGE_SIZE
            )
            found.extend(page.items)
            cursor = page.next_cursor
            if cursor is None:
                return found

    async def _poll_one(
        self, gateway: GatewayRegistration, tally: CaptureTally, budget: _ContentBudget
    ) -> None:
        try:
            outcome = await self._run(gateway, tally, budget)
        except Exception as exc:  # a poll must never crash the role
            logger.warning(
                "gateway poll failed",
                extra={
                    "event": "gateway_poll.failed",
                    "gateway_id": gateway.id,
                    "error": type(exc).__name__,
                },
            )
            outcome = _Outcome(status=f"poll_failed:{type(exc).__name__}"[:64])
        await self._record(gateway, outcome)

    async def _run(
        self, gateway: GatewayRegistration, capture: CaptureTally, budget: _ContentBudget
    ) -> _Outcome:
        if gateway.cloud != self._cloud:
            # Never bridge clouds: this worker's producer is registered for one cloud only.
            return _Outcome(status=STATUS_CLOUD_MISMATCH)
        if gateway.cloud == "government" and self._settings.capture_enabled:
            capture.government_skipped += 1
        if gateway.cloud == "government" and not self._settings.allow_unverified_government:
            logger.warning(
                "government gateway not polled: unverified opt-in not set",
                extra={"event": "gateway_poll.refused", "gateway_id": gateway.id},
            )
            return _Outcome(status=STATUS_REFUSED_GOVERNMENT)
        assert gateway.workspace_id is not None
        if gateway.poll_watermark is not None:
            self._accepted.forget_before(gateway.id, gateway.poll_watermark)
        now = self._clock()
        cfg = self._settings
        watermark = gateway.poll_watermark or now - timedelta(seconds=cfg.lookback_seconds)
        bounds = PollBounds(
            slice_length=_SLICE,
            max_pages=max(1, math.ceil(cfg.window_seconds / _SLICE.total_seconds())),
            max_window=timedelta(seconds=cfg.window_seconds),
            initial_lookback=timedelta(0),
        )
        connector = self._factory(gateway.cloud, bounds)
        try:
            result = await connector.poll(
                [
                    MonitorSource(SourceKind.APIM_GATEWAY, gateway.workspace_id),
                    MonitorSource(SourceKind.APIM_MCP, gateway.workspace_id),
                ],
                watermark=watermark,
            )
            cost_centers, metrics_failed = await self._cost_centers(connector, gateway, watermark)
            scope, content = await self._read_content(
                connector, gateway, watermark, result, capture
            )
        except RateLimitedError:
            return _Outcome(status=STATUS_RATE_LIMITED)
        except NeuroSphereError as exc:
            return _Outcome(status=f"poll_failed:{exc.code}"[:64])
        finally:
            await connector.close()

        tally: dict[str, int] = {}
        events = self._events(gateway, result, cost_centers, tally)
        # Events with content wait for their own request, keyed by id with any duplicate rows.
        # One whose content an earlier read of this window already had accepted goes in the
        # batch, without content: it is never posted to /interactions twice.
        held: dict[str, list[dict[str, Any]]] = {}
        batch: list[dict[str, Any]] = []
        again: set[str] = set()
        for event in events:
            event_id = event["id"]
            if event_id in content and self._accepted.has(gateway.id, event_id):
                again.add(event_id)
                batch.append(event)
            elif event_id in content:
                held.setdefault(event_id, []).append(event)
            else:
                batch.append(event)
        capture.content_already_accepted += len(again)
        try:
            await self._post(batch, capture)
            fallback = await self._post_content(
                gateway, scope, content, held, capture, budget, (watermark, result.next_watermark)
            )
            await self._post(fallback, capture)
        except IngestPostError as exc:
            # Nothing is acknowledged: the watermark stays, the window is re-polled and the
            # pipeline dedupes whatever did land. Content accepted here is remembered, so the
            # re-poll sends those events without it.
            logger.warning(
                "ingest post failed",
                extra={"event": "gateway_poll.ingest_failed", "status": exc.status},
            )
            return _Outcome(status=STATUS_INGEST_FAILED)
        finally:
            content.clear()

        fraction = result.coverage.fraction
        full = fraction == 1.0 and not result.partial
        if not full:
            logger.info(
                "gateway poll partial; unanswered slices are re-polled next tick",
                extra={
                    "event": "gateway_poll.partial",
                    "gateway_id": gateway.id,
                    "failed_sources": sorted(result.failed_sources.values()),
                },
            )
        lag_ms = result.freshness.lag_ms
        status = STATUS_OK
        if result.stalled_slice_start is not None:
            logger.warning(
                "gateway poll stalled: a slice is truncated at the minimum slice length",
                extra={
                    "event": "gateway_poll.stalled",
                    "gateway_id": gateway.id,
                    "stalled_slice_start": result.stalled_slice_start.isoformat(),
                    # Truncated source queries (not slices): one slice can add one per source.
                    "truncated_source_queries": result.truncated_pages,
                },
            )
            status = STATUS_STALLED
        elif result.rate_limited:
            status = STATUS_RATE_LIMITED  # completed slices are ingested, the rest is re-polled
        elif not full:
            status = STATUS_PARTIAL
        return _Outcome(
            status=status,
            watermark=result.next_watermark,
            freshness_seconds=None if lag_ms is None else lag_ms // 1000,
            coverage=fraction,
            attribution=PollAttribution(metrics_query_failed=metrics_failed, **tally),
        )

    async def _post(self, events: Sequence[Mapping[str, Any]], capture: CaptureTally) -> None:
        size = self._settings.batch_size
        for start in range(0, len(events), size):
            await self._post_batch(events[start : start + size], capture)

    async def _post_batch(self, batch: Sequence[Mapping[str, Any]], capture: CaptureTally) -> None:
        """One batch. With capture on, a 429 is waited out and retried a bounded number of times:
        content posts share the producer's bucket, and telemetry must still get through."""
        attempt = 0
        while True:
            try:
                await self._ingest.post(batch)
                return
            except IngestPostError as exc:
                if (
                    not self._settings.capture_enabled
                    or exc.status != 429
                    or attempt >= TELEMETRY_RETRIES
                ):
                    raise
                attempt += 1
                capture.telemetry_retries += 1
                await self._sleep(_telemetry_wait(exc.retry_after))

    async def _ask_scope(
        self, gateway: GatewayRegistration, capture: CaptureTally
    ) -> CaptureScope | None:
        """The current capture scope; ``None`` (no capture) for anything but a valid yes."""
        asked_at = self._clock()
        source_id = self._settings.source_id
        answer = await self._ingest.capture_scope(domain_id=gateway.domain_id, source_id=source_id)
        scope: CaptureScope | None = None
        try:
            if answer is not None:
                scope = scope_from_answer(
                    answer, source_id=source_id, domain_id=gateway.domain_id, asked_at=asked_at
                )
        except ValueError:
            answer = None
        if answer is None:
            capture.scope_failed += 1
        elif scope is None:
            capture.scope_denied += 1
        else:
            capture.scope_allowed += 1
        return scope

    async def _read_content(
        self,
        connector: MonitorPort,
        gateway: GatewayRegistration,
        start: datetime,
        result: PollResult,
        capture: CaptureTally,
    ) -> tuple[CaptureScope | None, dict[str, GatewayContent]]:
        """Message content by correlation id for the window ``result`` completed; best effort,
        never fails the poll. Empty unless every condition for capture holds."""
        if (
            not self._settings.capture_enabled
            or gateway.cloud == "government"
            or gateway.workspace_id is None
            or not isinstance(connector, GatewayContentPort)
            or result.next_watermark <= start
            # Without a gateway row there is no event to join content to, so none is read.
            or all(r.get("source_kind") != SourceKind.APIM_GATEWAY.value for r in result.records)
        ):
            return None, {}
        scope = await self._ask_scope(gateway, capture)
        if scope is None:
            return None, {}
        try:
            read = await connector.read_gateway_content(
                gateway.workspace_id, scope.authorization, start=start, end=result.next_watermark
            )
        except Exception as exc:  # content is optional
            capture.content_read_failed += 1
            logger.warning(
                "gateway content unavailable; events are sent without content",
                extra={
                    "event": "gateway_poll.content_read_failed",
                    "gateway_id": gateway.id,
                    "error": type(exc).__name__,
                },
            )
            return None, {}
        capture.content_read += len(read.items)
        capture.content_read_partial += read.partial
        return scope, {item.correlation_id: item for item in read.items}

    async def _post_content(
        self,
        gateway: GatewayRegistration,
        scope: CaptureScope | None,
        content: dict[str, GatewayContent],
        held: Mapping[str, list[dict[str, Any]]],
        capture: CaptureTally,
        budget: _ContentBudget,
        window: tuple[datetime, datetime],
    ) -> list[dict[str, Any]]:
        """Post each held event with its content, once, paced; the events to send without it."""
        fallback: list[dict[str, Any]] = []
        margin = timedelta(seconds=self._settings.capture_edge_margin_seconds)
        limit = self._settings.capture_post_timeout_seconds
        for event_id, rows in held.items():
            item = content.pop(event_id)
            blocked = budget.blocked()  # checked first: no detection work after the stop
            if blocked is None and scope is not None and self._clock() >= scope.expires_at:
                scope = await self._ask_scope(gateway, capture)
            posted: InteractionPost | None = None
            if blocked is None and scope is not None:
                if _near_edge(rows[0]["data"], *window, margin):
                    capture.window_edge_truncated += 1
                    item = dataclasses.replace(item, prompt_truncated=True, response_truncated=True)
                # Off the event loop: detection on a long message takes noticeable CPU time.
                envelope = await asyncio.to_thread(
                    content_envelope, rows[0]["data"], item, scope.authorization
                )
                if envelope == "redaction_failed":
                    capture.redaction_failed += 1
                elif not isinstance(envelope, str):
                    blocked = await budget.slot()
                    if blocked is None:
                        posted = await self._post_interaction(rows[0], envelope, limit)
            if posted is not None and (posted.capture is not None or posted.ambiguous):
                # Remembered at once (ids only), before anything else in this window can fail:
                # a timeout may have been stored too, and content is never posted twice.
                self._accepted.add(gateway.id, event_id, _event_time(rows[0]["data"]))
            if posted is not None and posted.capture is not None:
                capture.content_posted += 1
                capture.captured += posted.capture == "captured"
                continue
            _count_metadata_only(capture, blocked, posted, budget)
            fallback.extend(rows)
        return fallback

    async def _post_interaction(
        self, event: Mapping[str, Any], envelope: Mapping[str, Any], limit: float
    ) -> InteractionPost:
        """One content post, abandoned after ``limit`` seconds (then ambiguous: it may have
        reached the edge)."""
        try:
            async with asyncio.timeout(limit):
                return await self._ingest.post_interaction(event, envelope)
        except TimeoutError:
            return InteractionPost(ambiguous=True)

    async def _cost_centers(
        self, connector: MonitorPort, gateway: GatewayRegistration, watermark: datetime
    ) -> tuple[CostCenterIndex | None, bool]:
        """Token-metric cost centers for the same window; best effort, never fails the poll.

        Kept as its own query so a missing or throttled Application Insights app only costs the
        cost-center tag: the gateway watermark and coverage are unaffected.
        """
        if self._metrics_app_id is None:
            return None, False
        try:
            metrics = await connector.poll(
                [MonitorSource(SourceKind.APIM_USAGE_METRICS, self._metrics_app_id)],
                watermark=watermark,
            )
        except Exception as exc:  # attribution is optional
            logger.warning(
                "token metrics unavailable; gateway events carry no cost center",
                extra={
                    "event": "gateway_poll.metrics_failed",
                    "gateway_id": gateway.id,
                    "error": type(exc).__name__,
                },
            )
            return None, True
        index = CostCenterIndex(
            row
            for row in metrics.records
            if row.get("source_kind") == SourceKind.APIM_USAGE_METRICS.value
        )
        return index, False

    def _events(
        self,
        gateway: GatewayRegistration,
        result: PollResult,
        cost_centers: CostCenterIndex | None = None,
        tally: dict[str, int] | None = None,
    ) -> list[dict[str, Any]]:
        counts = tally if tally is not None else {}
        events: list[dict[str, Any]] = []
        skipped = 0
        for row in result.records:
            kind = row.get("source_kind")
            cost_center: str | None = None
            try:
                if kind == SourceKind.APIM_GATEWAY.value:
                    mapped = map_gateway_row(
                        row,
                        cloud=gateway.cloud,
                        customer_id=gateway.customer_id,
                        source_id=self._settings.source_id,
                        domain_id=gateway.domain_id,
                        cost_centers=cost_centers,
                    )
                    telemetry = mapped.telemetry  # the unpriced cost side is not posted (D2)
                    cost_center = (mapped.cost.tags or {}).get("cost_center")
                    how = "row" if cost_center_tags(row) else None
                    if how is None and cost_centers is not None:
                        how = cost_centers.lookup_with_source(row)[1]
                    key = "unattributed" if cost_center is None else f"attributed_{how}"
                    counts[key] = counts.get(key, 0) + 1
                elif kind == SourceKind.APIM_MCP.value:
                    telemetry = map_mcp_row(
                        row,
                        cloud=gateway.cloud,
                        customer_id=gateway.customer_id,
                        source_id=self._settings.source_id,
                        domain_id=gateway.domain_id,
                    ).telemetry
                else:
                    skipped += 1
                    continue
            except ValueError:
                skipped += 1
                continue
            events.append(_cloud_event(telemetry, cost_center))
        if skipped:
            logger.warning(
                "rows skipped: unmappable",
                extra={"event": "gateway_poll.skipped", "count": skipped},
            )
        return events

    async def _record(self, gateway: GatewayRegistration, outcome: _Outcome) -> None:
        current = gateway
        for attempt in range(2):
            if current.etag is None:
                return
            updated = _apply(current, outcome, self._clock())
            try:
                await self._store.replace(updated, if_match=current.etag)
            except StaleVersionError:
                if attempt == 1:
                    logger.warning(
                        "gateway registration changed concurrently; poll result dropped",
                        extra={"event": "gateway_poll.stale", "gateway_id": gateway.id},
                    )
                    return
                fresh = await self._store.get(gateway.customer_id, gateway.domain_id, gateway.id)
                if fresh is None:
                    return
                current = fresh
            else:
                if updated.poll_watermark is not None:
                    # That part of the window is never read again: forget its accepted content.
                    self._accepted.forget_before(gateway.id, updated.poll_watermark)
                return


def _count_metadata_only(
    capture: CaptureTally,
    blocked: _Blocked | None,
    posted: InteractionPost | None,
    budget: _ContentBudget,
) -> None:
    """Count one exchange sent as metadata only, by reason; a 429 stops content for the tick."""
    capture.fallback += 1
    if blocked == "stopped":
        capture.metadata_only_stopped += 1
    elif blocked == "deadline":
        capture.metadata_only_deadline += 1
    elif posted is None:
        return  # redaction failed, no text left, or no scope: counted where it was decided
    elif posted.ambiguous:
        capture.content_post_ambiguous += 1
    elif posted.status == 429:
        capture.metadata_only_rate_limited += 1
        budget.stopped = True
    else:
        capture.content_post_refused += 1


def _log_capture(tally: CaptureTally) -> None:
    """One line of counts per tick; never a content value, correlation id or exception."""
    if tally.government_skipped:
        logger.warning(
            "gateway content not captured: unverified in Government",
            extra={
                "event": "gateway_poll.capture_refused",
                "reason": REASON_GOVERNMENT_UNVERIFIED,
                "gateways": tally.government_skipped,
            },
        )
    logger.info(
        "gateway content capture",
        extra={"event": "gateway_poll.capture", "capture": asdict(tally)},
    )


def _apply(gateway: GatewayRegistration, outcome: _Outcome, now: datetime) -> GatewayRegistration:
    changes: dict[str, Any] = {"poll_status": outcome.status, "updated_at": now}
    if outcome.attribution is not None:
        changes["poll_attribution"] = outcome.attribution
    watermark = outcome.watermark
    if watermark is not None and (
        gateway.poll_watermark is None or watermark > gateway.poll_watermark
    ):
        changes["poll_watermark"] = watermark
    if watermark is not None:
        if outcome.freshness_seconds is not None:
            changes["freshness_seconds"] = outcome.freshness_seconds
        if outcome.coverage is not None:
            changes["coverage"] = outcome.coverage
    return gateway.model_copy(update=changes)
