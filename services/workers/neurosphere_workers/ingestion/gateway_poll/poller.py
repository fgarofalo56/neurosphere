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
5. Post the events whose content could not be sent (redaction failed, post refused) as plain
   telemetry. Only a failure here holds the window.

Content is sent at most once per poll of a window. A window that is held in step 5, or whose
watermark could not be stored, is polled again, and an exchange whose content was already accepted
can then be captured a second time; the step 5 case is counted as ``may_recapture``. Content lives
in local variables only and is logged as counts.
"""

from __future__ import annotations

import asyncio
import logging
import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Final, Protocol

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
    "COST_CENTER_EXTENSION",
    "STATUS_CLOUD_MISMATCH",
    "STATUS_INGEST_FAILED",
    "STATUS_OK",
    "STATUS_PARTIAL",
    "STATUS_RATE_LIMITED",
    "STATUS_REFUSED_GOVERNMENT",
    "STATUS_STALLED",
    "ConnectorFactory",
    "GatewayPoller",
    "IngestClient",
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
    """The ingest API did not accept a batch. Carries the status only, never headers or body."""

    def __init__(self, status: int | None) -> None:
        super().__init__(f"ingest_post_failed:{status}")
        self.status = status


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
            raise IngestPostError(response.status_code)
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
    ) -> str | None:
        """Post one event with its content, once. The edge's ``capture`` word (``unknown`` when
        the 202 body is unreadable), or ``None`` when the event was not accepted.

        Returns instead of raising: an ``httpx`` error keeps the request, and so the content.
        """
        try:
            response = await self._client.post(
                self._interactions_url,
                json={"event": event, "content": content},
                headers={"Authorization": self._authorization},
            )
        except Exception:  # whatever it is, it may hold the content
            return None
        if response.status_code != 202:
            return None
        try:
            return str(response.json()["capture"])
        except (ValueError, KeyError, TypeError):
            return "unknown"


@dataclass(frozen=True, slots=True)
class _Outcome:
    status: str
    watermark: datetime | None = None
    freshness_seconds: int | None = None
    coverage: float | None = None
    attribution: PollAttribution | None = None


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
    ) -> None:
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

    async def tick(self) -> None:
        tally = CaptureTally()
        try:
            for domain_id in self._domain_ids:
                for gateway in await self._registrations(domain_id):
                    if gateway.workspace_id is None:
                        continue  # no Log Analytics workspace discovered for this gateway yet
                    await self._poll_one(gateway, tally)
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

    async def _poll_one(self, gateway: GatewayRegistration, tally: CaptureTally) -> None:
        try:
            outcome = await self._run(gateway, tally)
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

    async def _run(self, gateway: GatewayRegistration, capture: CaptureTally) -> _Outcome:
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
        held: dict[str, list[dict[str, Any]]] = {}
        batch: list[dict[str, Any]] = []
        for event in events:
            (held.setdefault(event["id"], []) if event["id"] in content else batch).append(event)
        posted_before = capture.content_posted
        try:
            await self._post(batch)
            await self._post(await self._post_content(gateway, scope, content, held, capture))
        except IngestPostError as exc:
            capture.may_recapture += capture.content_posted - posted_before
            # Nothing is acknowledged: the watermark stays, the window is re-polled and the
            # pipeline dedupes whatever did land.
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

    async def _post(self, events: Sequence[Mapping[str, Any]]) -> None:
        size = self._settings.batch_size
        for start in range(0, len(events), size):
            await self._ingest.post(events[start : start + size])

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
    ) -> list[dict[str, Any]]:
        """Post each held event with its content, once; the events to send without content."""
        fallback: list[dict[str, Any]] = []
        for event_id, rows in held.items():
            item = content.pop(event_id)
            if scope is not None and self._clock() >= scope.expires_at:
                scope = await self._ask_scope(gateway, capture)
            accepted: str | None = None
            if scope is not None:
                # Off the event loop: detection on a long message takes noticeable CPU time.
                envelope = await asyncio.to_thread(
                    content_envelope, rows[0]["data"], item, scope.authorization
                )
                if envelope == "redaction_failed":
                    capture.redaction_failed += 1
                elif not isinstance(envelope, str):
                    accepted = await self._ingest.post_interaction(rows[0], envelope)
            if accepted is None:
                capture.fallback += 1
                fallback.extend(rows)
                continue
            capture.content_posted += 1
            capture.captured += accepted == "captured"
        return fallback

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
                return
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
