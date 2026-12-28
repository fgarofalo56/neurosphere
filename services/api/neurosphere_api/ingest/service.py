"""Ingest service: all edge logic, unit-testable without HTTP. Handlers only call this.

Order of work for one request: authenticate (401) -> edge/registration cloud match (403) ->
rate limit (429) -> [router reads the body under the size cap] -> in-flight cap (429, PRP-84)
-> depth scan -> parse ->
drop prompt/response bodies -> verify claims (403, nothing published) -> map and validate each
item (invalid items rejected individually) -> publish the valid ones -> result.
An item whose message would hold U+0000 is an invalid item (``invalid_event``).

Opt-in capture (PRP-103): when an :class:`~neurosphere_api.ingest.capture.EdgeCapture` is
attached and active, the OTLP traces and CloudEvents telemetry paths extract body parts from the
parsed document BEFORE the drop, and after mapping put the pipeline's ``payload_ref`` on the
mapped ``TelemetryEvent`` before its hub message is built. The service drops its own references
to the parsed document and the extracted parts before publish; this is reference hygiene, not
erasure: the raw request bytes (and any copies Python has not yet collected) stay in memory
until the request completes. With no capture attached (or capture off) the path is unchanged.

Content push (PRP-111): :meth:`IngestService.ingest_with_content` takes one telemetry CloudEvent
and its ``ContentEnvelope``. The content is detached before any walk of the document and goes
only to the same capture pipeline; nothing wrong with it ever costs the telemetry event.
:meth:`IngestService.capture_scope` tells a producer whether sending content is worth it.

Only that pipeline sets ``payload_ref``: one in a producer's telemetry data would claim a capture
that never happened, so it is removed and counted in ``dropped_fields`` before validation.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any, Final, get_args

from neurosphere_contracts.cost.v1.cost_record import CostRecord
from neurosphere_contracts.telemetry.v1.telemetry_event import TelemetryEvent
from neurosphere_core.errors import ForbiddenError, InvalidSchemaError, RateLimitedError
from neurosphere_core.interactions import ExtractedBody, PartName
from neurosphere_core.payload import (
    CLOUDEVENT_TYPE_COST,
    CLOUDEVENT_TYPE_TELEMETRY,
    COST_CENTER_EXTENSION,
    COST_CENTER_TAG,
    HubMessage,
    HubMessageKind,
    contains_nul,
    drop_body_fields,
    sanitize_cost_center,
)
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from neurosphere_api.ingest import otlp_mapping as om
from neurosphere_api.ingest.auth import Authenticator, ProducerRegistration
from neurosphere_api.ingest.capture import (
    CaptureJob,
    CaptureOutcome,
    EdgeCapture,
    edge_correlation_id,
    max_part_chars_of,
    surviving_items,
)
from neurosphere_api.ingest.cloudevents import BATCH_MEDIA_TYPE, STRUCTURED_MEDIA_TYPE, CloudEvent
from neurosphere_api.ingest.limits import TokenBucketLimiter, check_depth
from neurosphere_api.ingest.publisher import Publisher
from neurosphere_api.ingest.reasons import ContentDropReason, ReasonCode
from neurosphere_api.ingest.settings import IngestSettings

#: Retry-After for an overloaded edge: short, the in-flight slots free in milliseconds.
_OVERLOAD_RETRY_AFTER_SECONDS = 1
#: How long a producer may reuse a capture-scope answer: the bound on how long it keeps sending
#: content (dropped here) after a policy is turned off.
CAPTURE_SCOPE_CACHE_TTL_SECONDS: Final = 60
#: The telemetry field only the capture pipeline may set.
_PAYLOAD_REF: Final = "payload_ref"
_PART_NAMES: Final[tuple[PartName, ...]] = get_args(PartName)


class RejectedItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    index: int
    reason_code: ReasonCode


class IgnoredItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str
    reason_code: ReasonCode


class IngestResult(BaseModel):
    """202 body. Counts and reason codes only; never payload values."""

    model_config = ConfigDict(extra="forbid")
    accepted: int
    rejected: list[RejectedItem] = Field(default_factory=list)
    ignored: list[IgnoredItem] = Field(default_factory=list)
    dropped_fields: dict[str, int] = Field(default_factory=dict)


class ContentIngestResult(IngestResult):
    """202 body of the content route: the event's result and what became of its content.

    ``capture`` never says why: the reason codes are counted on the capture status.
    """

    capture: CaptureOutcome


class CaptureScopeAnswer(BaseModel):
    """Whether content for one source and domain would be captured, and nothing else: no reason
    for a refusal, no sampling, no other policy detail."""

    model_config = ConfigDict(extra="forbid")
    allowed: bool
    parts: list[PartName]
    max_part_chars: int
    capture_policy_version: int | None
    cache_ttl_seconds: int


def _utc_z(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f") + "Z"


def _forbidden(reason: ReasonCode) -> ForbiddenError:
    return ForbiddenError("Payload claims do not match the producer registration.", reason=reason)


def resolve_scope(producer: ProducerRegistration, claims: om.Claims) -> om.Scope:
    """Check payload claims against the registration. Absent claims are filled from it."""
    if claims.customer_id is not None and claims.customer_id != producer.customer_id:
        raise _forbidden(ReasonCode.CLAIM_MISMATCH)
    if claims.cloud is not None and claims.cloud != producer.cloud:
        raise _forbidden(ReasonCode.CLAIM_MISMATCH)
    source = claims.source_id
    if source is None:
        if len(producer.sources) != 1:
            raise _forbidden(ReasonCode.CLAIM_MISMATCH)
        source = next(iter(producer.sources))
    elif source not in producer.sources:
        raise _forbidden(ReasonCode.CLAIM_MISMATCH)
    return om.Scope(cloud=producer.cloud, customer_id=producer.customer_id, source_id=source)


class IngestService:
    def __init__(
        self,
        *,
        settings: IngestSettings,
        edge_cloud: str,
        authenticator: Authenticator,
        publisher: Publisher,
        limiter: TokenBucketLimiter,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.settings = settings
        self._edge_cloud = edge_cloud
        self._authenticator = authenticator
        self._publisher = publisher
        self._limiter = limiter
        self._now = now
        # Cost records whose own tags.cost_center differed from the extension (record wins).
        self.cost_center_mismatches = 0
        # In-flight cap (PRP-84): a plain counter is a non-blocking acquire because the check
        # and the increment have no await between them on the event loop.
        self._in_flight = 0
        #: Requests turned away with 429 ``ingest_overloaded`` (``ingest_overloaded_total``).
        self.overloaded = 0
        self._capture: EdgeCapture | None = None

    # -- opt-in capture (PRP-103) ----------------------------------------------------------
    def attach_capture(self, capture: EdgeCapture | None) -> None:
        """Attach (or with ``None`` detach) the capture adapter. Capture runs only while it is
        :attr:`EdgeCapture.active`; otherwise the edge behaves exactly as without it."""
        self._capture = capture

    @property
    def capture(self) -> EdgeCapture | None:
        return self._capture

    def _active_capture(self) -> EdgeCapture | None:
        capture = self._capture
        if capture is None or not capture.active:
            return None
        return capture

    def _load(self, raw: bytes) -> Any:
        check_depth(raw, self.settings.max_depth)
        try:
            return json.loads(raw)
        except (ValueError, RecursionError) as exc:
            raise InvalidSchemaError(
                "Body is not valid JSON.", reason=ReasonCode.MALFORMED_JSON
            ) from exc

    async def _apply_capture(
        self,
        capture: EdgeCapture,
        producer: ProducerRegistration,
        jobs: list[CaptureJob],
        messages: list[HubMessage],
        received_at: str,
        correlation_id: str | None,
    ) -> None:
        """Capture every job and rebuild the message of each event that got a ``payload_ref``
        (the updated event is what the hub message is built from). A shed or failure leaves the
        message as mapped; nothing here can fail the telemetry item."""
        if not jobs:
            return
        for job, event in await capture.run(jobs, edge_correlation_id(correlation_id)):
            try:
                messages[job.slot] = self._telemetry_message(
                    producer, job.scope, event, received_at, job.cost_center
                )
            except ValidationError:
                # Never expected; the item is published as mapped, without the pointer.
                capture.count_failure("message_rejected")

    # -- admission -------------------------------------------------------------------------
    def authorize(self, authorization: str | None) -> ProducerRegistration:
        producer = self.authenticate_producer(authorization)
        self._limiter.acquire(producer.producer_id)
        return producer

    def authenticate_producer(self, authorization: str | None) -> ProducerRegistration:
        """The credential and cloud check of :meth:`authorize` without taking an ingest rate
        token (PRP-114: the decision route has its own per-producer budget). 401 with the same
        body as ingest for a missing, unknown, disabled or wrong credential; 403
        ``cloud_mismatch`` for a producer registered for the other cloud."""
        producer = self._authenticator.authenticate(authorization)
        if producer.cloud != self._edge_cloud:
            # Never accept Government data on a Commercial edge (or the reverse).
            raise _forbidden(ReasonCode.CLOUD_MISMATCH)
        return producer

    @property
    def in_flight(self) -> int:
        return self._in_flight

    @contextmanager
    def admit(self) -> Iterator[None]:
        """Hold one in-flight slot for the request; raise 429 ``ingest_overloaded`` when the
        cap (``NS_INGEST_MAX_IN_FLIGHT``) is full. Never waits, never queues, publishes nothing
        for a refused request. Unset cap means unlimited."""
        cap = self.settings.max_in_flight
        if cap is not None and self._in_flight >= cap:
            self.overloaded += 1
            raise RateLimitedError(
                _OVERLOAD_RETRY_AFTER_SECONDS,
                "Ingest is at capacity; retry later.",
                reason=ReasonCode.INGEST_OVERLOADED,
            )
        self._in_flight += 1
        try:
            yield
        finally:
            self._in_flight -= 1

    # -- parsing ---------------------------------------------------------------------------
    def _parse(self, raw: bytes) -> tuple[Any, dict[str, int]]:
        return drop_body_fields(self._load(raw))

    @staticmethod
    def _envelope_error() -> InvalidSchemaError:
        return InvalidSchemaError("Unexpected document shape.", reason=ReasonCode.INVALID_ENVELOPE)

    @staticmethod
    def _list_of(container: Any, key: str) -> list[Any]:
        value = container.get(key) if isinstance(container, Mapping) else None
        if value is None:
            return []
        if not isinstance(value, list):
            raise IngestService._envelope_error()
        return value

    def _message(
        self,
        producer: ProducerRegistration,
        *,
        kind: HubMessageKind,
        event_id: str,
        scope: om.Scope,
        received_at: str,
        request_id: str | None,
        data: dict[str, Any],
        cost_center: str | None = None,
    ) -> HubMessage:
        """Every published message is built here. Raises ``MappingError`` when what would be
        published holds U+0000."""
        if contains_nul([event_id, request_id, cost_center, data]):
            raise om.MappingError(ReasonCode.INVALID_EVENT)
        return HubMessage(
            kind=kind,
            event_id=event_id,
            cloud=producer.cloud,
            customer_id=producer.customer_id,
            source_id=scope.source_id,
            producer_id=producer.producer_id,
            received_at=received_at,
            request_id=request_id,
            observation_kind=producer.sources[scope.source_id],
            cost_center=cost_center,
            data=data,
        )

    def _telemetry_message(
        self,
        producer: ProducerRegistration,
        scope: om.Scope,
        event: TelemetryEvent,
        at: str,
        cost_center: str | None = None,
    ) -> HubMessage:
        return self._message(
            producer,
            kind=HubMessageKind.TELEMETRY,
            event_id=event.event_id.root,
            scope=scope,
            received_at=at,
            request_id=event.request_id.root if event.request_id else None,
            data=event.model_dump(mode="json"),
            cost_center=cost_center,
        )

    async def _finish(
        self,
        messages: list[HubMessage],
        rejected: list[RejectedItem],
        ignored: list[IgnoredItem],
        dropped: dict[str, int],
    ) -> IngestResult:
        if messages:
            await self._publisher.publish(messages)
        return IngestResult(
            accepted=len(messages), rejected=rejected, ignored=ignored, dropped_fields=dropped
        )

    # -- OTLP traces -----------------------------------------------------------------------
    async def ingest_otlp_traces(
        self,
        producer: ProducerRegistration,
        raw: bytes,
        *,
        correlation_id: str | None = None,
    ) -> IngestResult:
        capture = self._active_capture()
        bodies: list[ExtractedBody | None] | None = None
        if capture is None:
            doc, dropped = self._parse(raw)
        else:
            parsed = self._load(raw)
            # Before the drop.
            bodies = capture.collect(self._raw_spans(parsed), spans=True)
            doc, dropped = drop_body_fields(parsed)
            del parsed
        received_at = _utc_z(self._now())
        messages: list[HubMessage] = []
        rejected: list[RejectedItem] = []
        jobs: list[CaptureJob] = []
        index = 0
        identity_drops: Counter[str] = Counter()
        for resource_spans in self._list_of(doc, "resourceSpans"):
            resource = (
                resource_spans.get("resource") if isinstance(resource_spans, Mapping) else None
            )
            scope = resolve_scope(producer, om.resource_claims(resource))
            for scope_spans in self._list_of(resource_spans, "scopeSpans"):
                for span in self._list_of(scope_spans, "spans"):
                    try:
                        event = om.map_span(
                            span, scope, received_at, resource=resource, drops=identity_drops
                        )
                        message = self._telemetry_message(producer, scope, event, received_at)
                        if bodies is not None and capture is not None:
                            body = bodies[index] if index < len(bodies) else None
                            if body is not None:
                                kind = producer.sources[scope.source_id]
                                jobs.append(CaptureJob(len(messages), scope, kind, event, body))
                        messages.append(message)
                    except om.MappingError as exc:
                        rejected.append(RejectedItem(index=index, reason_code=exc.reason))
                    index += 1
        for key, count in identity_drops.items():
            dropped[key] = dropped.get(key, 0) + count
        if capture is not None and bodies is not None:
            await self._apply_capture(
                capture, producer, jobs, messages, received_at, correlation_id
            )
            # Drop our references to the extracted parts before publish (raw bytes stay alive).
            jobs.clear()
            bodies.clear()
        return await self._finish(messages, rejected, [], dropped)

    @staticmethod
    def _raw_spans(parsed: Any) -> list[Any]:
        """Every span of the parsed (not yet dropped) document, in the order the mapping loop
        visits the dropped one. Shape errors yield nothing here; the loop reports them."""
        spans: list[Any] = []
        top = parsed.get("resourceSpans") if isinstance(parsed, Mapping) else None
        for resource_spans in surviving_items(top):
            middle = (
                resource_spans.get("scopeSpans") if isinstance(resource_spans, Mapping) else None
            )
            for scope_spans in surviving_items(middle):
                inner = scope_spans.get("spans") if isinstance(scope_spans, Mapping) else None
                spans.extend(surviving_items(inner))
        return spans

    # -- OTLP metrics ----------------------------------------------------------------------
    async def ingest_otlp_metrics(self, producer: ProducerRegistration, raw: bytes) -> IngestResult:
        doc, dropped = self._parse(raw)
        received_at = _utc_z(self._now())
        messages: list[HubMessage] = []
        rejected: list[RejectedItem] = []
        ignored: list[IgnoredItem] = []
        index = 0
        for r, resource_metrics in enumerate(self._list_of(doc, "resourceMetrics")):
            resource = (
                resource_metrics.get("resource") if isinstance(resource_metrics, Mapping) else None
            )
            scope = resolve_scope(producer, om.resource_claims(resource))
            for s, scope_metrics in enumerate(self._list_of(resource_metrics, "scopeMetrics")):
                for m, metric in enumerate(self._list_of(scope_metrics, "metrics")):
                    path = f"resourceMetrics/{r}/scopeMetrics/{s}/metrics/{m}"
                    points, why = self._metric_points(metric)
                    if why is not None:
                        ignored.append(IgnoredItem(path=path, reason_code=why))
                        continue
                    for point in points:
                        try:
                            event = om.map_metric_point(
                                str(metric["name"]), point, scope, received_at
                            )
                            messages.append(
                                self._telemetry_message(producer, scope, event, received_at)
                            )
                        except om.MappingError as exc:
                            rejected.append(RejectedItem(index=index, reason_code=exc.reason))
                        index += 1
        return await self._finish(messages, rejected, ignored, dropped)

    @staticmethod
    def _metric_points(metric: Any) -> tuple[list[Any], ReasonCode | None]:
        if not isinstance(metric, Mapping):
            return [], ReasonCode.UNSUPPORTED_METRIC_TYPE
        kind = om.metric_kind(metric)
        if kind not in ("sum", "gauge"):
            return [], ReasonCode.UNSUPPORTED_METRIC_TYPE
        if metric.get("name") not in om.TOKEN_METRICS:
            return [], ReasonCode.UNMAPPED_METRIC_NAME
        body = metric[kind]
        if kind == "sum" and (
            not isinstance(body, Mapping)
            or body.get("aggregationTemporality") not in (2, "AGGREGATION_TEMPORALITY_DELTA")
        ):
            # Cumulative sums would be double counted downstream, so only deltas are mapped.
            return [], ReasonCode.UNSUPPORTED_TEMPORALITY
        points = body.get("dataPoints") if isinstance(body, Mapping) else None
        return (points if isinstance(points, list) else []), None

    # -- CloudEvents -----------------------------------------------------------------------
    async def ingest_events(
        self,
        producer: ProducerRegistration,
        raw: bytes,
        content_type: str,
        *,
        correlation_id: str | None = None,
    ) -> IngestResult:
        media = content_type.split(";", 1)[0].strip().lower()
        if media not in (STRUCTURED_MEDIA_TYPE, BATCH_MEDIA_TYPE):
            raise InvalidSchemaError(
                "Unsupported media type.", reason=ReasonCode.UNSUPPORTED_MEDIA_TYPE
            )
        capture = self._active_capture()
        bodies: list[ExtractedBody | None] | None = None
        if capture is None:
            doc, dropped = self._parse(raw)
        else:
            parsed = self._load(raw)
            # Before the drop. A structured event is its own single item.
            raw_items = surviving_items(parsed) if isinstance(parsed, list) else [parsed]
            bodies = capture.collect(raw_items)
            del raw_items
            doc, dropped = drop_body_fields(parsed)
            del parsed
        if media == BATCH_MEDIA_TYPE:
            if not isinstance(doc, list):
                raise self._envelope_error()
            items: list[Any] = doc
        else:
            if not isinstance(doc, dict):
                raise self._envelope_error()
            items = [doc]

        received_at = _utc_z(self._now())
        messages: list[HubMessage] = []
        rejected: list[RejectedItem] = []
        jobs: list[CaptureJob] = []
        for index, item in enumerate(items):
            try:
                message, scope, telemetry = self._cloudevent_item(
                    producer, item, received_at, dropped
                )
                if bodies is not None and telemetry is not None:
                    body = bodies[index] if index < len(bodies) else None
                    if body is not None:
                        kind = producer.sources[scope.source_id]
                        jobs.append(
                            CaptureJob(
                                len(messages), scope, kind, telemetry, body, message.cost_center
                            )
                        )
                messages.append(message)
            except om.MappingError as exc:
                rejected.append(RejectedItem(index=index, reason_code=exc.reason))
        if capture is not None and bodies is not None:
            await self._apply_capture(
                capture, producer, jobs, messages, received_at, correlation_id
            )
            # Drop our references to the extracted parts before publish (raw bytes stay alive).
            jobs.clear()
            bodies.clear()
        return await self._finish(messages, rejected, [], dropped)

    # -- content push (PRP-111) ------------------------------------------------------------
    def _load_private(self, raw: bytes) -> Any:
        """:meth:`_load` for a body that holds content: the parser's error keeps the whole
        document, so the error raised here has neither cause nor context."""
        check_depth(raw, self.settings.max_depth)
        try:
            return json.loads(raw)
        except (ValueError, RecursionError):
            malformed = InvalidSchemaError(
                "Body is not valid JSON.", reason=ReasonCode.MALFORMED_JSON
            )
        raise malformed

    async def ingest_with_content(
        self,
        producer: ProducerRegistration,
        raw: bytes,
        *,
        correlation_id: str | None = None,
    ) -> ContentIngestResult:
        """``{"event": <CloudEvent>, "content": <ContentEnvelope>}``: the event as one
        ``/events`` item (telemetry only), the content to the capture pipeline or nowhere.

        A missing or unusable ``content`` is a content problem, not a shape error.
        """
        doc = self._load_private(raw)
        if (
            not isinstance(doc, dict)
            or not doc.keys() <= {"event", "content"}
            or not isinstance(doc.get("event"), dict)
        ):
            raise self._envelope_error()
        content = doc.pop("content", None)  # detached before any walk of the document
        item, dropped = drop_body_fields(doc["event"])
        del doc

        capture = self._active_capture()
        if capture is None:
            content = None  # never looked at
            if self._capture is not None:
                self._capture.count_inactive()
        outcome: CaptureOutcome = "skipped_no_policy"
        received_at = _utc_z(self._now())
        messages: list[HubMessage] = []
        rejected: list[RejectedItem] = []
        try:
            message, scope, telemetry = self._cloudevent_item(
                producer, item, received_at, dropped, telemetry_only=True
            )
        except om.MappingError as exc:
            rejected.append(RejectedItem(index=0, reason_code=exc.reason))
            if capture is not None:
                capture.count_dropped(ContentDropReason.EVENT_REJECTED)
                outcome = "dropped"
        else:
            messages.append(message)
            if capture is not None and telemetry is not None:
                outcome, captured = await capture.capture_content(
                    content,
                    scope=scope,
                    event=telemetry,
                    source_kind=producer.sources[scope.source_id],
                    correlation_id=edge_correlation_id(correlation_id),
                )
                if captured is not None:
                    try:
                        messages[0] = self._telemetry_message(
                            producer, scope, captured, received_at, message.cost_center
                        )
                    except ValidationError:
                        # Never expected; the item is published as mapped, without the pointer.
                        capture.count_failure("message_rejected")
                        outcome = "failed"
        del content  # drop our reference before publish (raw bytes stay alive)
        result = await self._finish(messages, rejected, [], dropped)
        return ContentIngestResult(
            accepted=result.accepted,
            rejected=result.rejected,
            ignored=result.ignored,
            dropped_fields=result.dropped_fields,
            capture=outcome,
        )

    def capture_scope(self, producer: ProducerRegistration, raw: bytes) -> CaptureScopeAnswer:
        """``{"domain_id": str, "source_id"?: str}``: would content for it be captured?

        The source must be one of the caller's own (403 otherwise, as for a payload claim); a
        domain that is not covered, unknown or foreign all get the same refusal.
        """
        doc = self._load_private(raw)
        if not isinstance(doc, dict) or not doc.keys() <= {"domain_id", "source_id"}:
            raise self._envelope_error()
        domain_id, source_id = doc.get("domain_id"), doc.get("source_id")
        if not isinstance(domain_id, str) or not isinstance(source_id, str | None):
            raise self._envelope_error()
        scope = resolve_scope(producer, om.Claims(None, source_id, None))
        capture = self._capture
        kind = producer.sources[scope.source_id]
        policy = None if capture is None else capture.policy_for(scope, domain_id, kind)
        allowed = frozenset[str]() if policy is None else {part.root for part in policy.parts}
        return CaptureScopeAnswer(
            allowed=policy is not None,
            parts=[name for name in _PART_NAMES if name in allowed],
            max_part_chars=0 if policy is None else max_part_chars_of(policy),
            capture_policy_version=None if policy is None else policy.version,
            cache_ttl_seconds=CAPTURE_SCOPE_CACHE_TTL_SECONDS,
        )

    @staticmethod
    def _cost_request_id(event: CloudEvent, data: dict[str, Any]) -> str | None:
        """Attribution request id of a cost event (#31). Removes ``request_id`` from ``data``
        (the CostRecord contract has no such field).

        The ``nsrequestid`` extension is canonical. A ``request_id`` inside the data that
        disagrees with it is rejected (``request_id_mismatch``); when only the data one is
        present it is used for attribution. A non-string or out-of-range value is
        ``invalid_event``. See docs/runbooks/ingest-cost-attribution.md.
        """
        if "request_id" not in data:
            return event.request_id
        value = data.pop("request_id")
        if not isinstance(value, str) or not 0 < len(value) <= 256:
            raise om.MappingError(ReasonCode.INVALID_EVENT)
        if event.request_id is not None and event.request_id != value:
            raise om.MappingError(ReasonCode.REQUEST_ID_MISMATCH)
        return value

    def _merge_cost_center_tag(self, data: dict[str, Any], extension: str | None) -> None:
        """Stamp the extension cost center into ``tags``; the record's own tag wins (counted)."""
        if extension is None:
            return
        tags = data.get("tags")
        if tags is None:
            data["tags"] = {COST_CENTER_TAG: extension}
            return
        if not isinstance(tags, dict):
            return  # the contract rejects it
        own = tags.get(COST_CENTER_TAG)
        if own is None:
            if len(tags) < 16:
                data["tags"] = {**tags, COST_CENTER_TAG: extension}
        elif own != extension:
            self.cost_center_mismatches += 1

    def _cloudevent_item(
        self,
        producer: ProducerRegistration,
        item: Any,
        received_at: str,
        dropped: dict[str, int],
        *,
        telemetry_only: bool = False,
    ) -> tuple[HubMessage, om.Scope, TelemetryEvent | None]:
        """The hub message of one CloudEvent, its stamped scope and (telemetry only) the
        validated ``TelemetryEvent`` the message was built from. Counts a removed
        ``payload_ref`` in ``dropped``."""
        try:
            event = CloudEvent.model_validate(item)
        except ValidationError as exc:
            raise om.MappingError(ReasonCode.INVALID_CLOUDEVENT) from exc
        if event.type != CLOUDEVENT_TYPE_TELEMETRY and (
            telemetry_only or event.type != CLOUDEVENT_TYPE_COST
        ):
            raise om.MappingError(ReasonCode.UNSUPPORTED_EVENT_TYPE)
        if event.data is None:
            raise om.MappingError(ReasonCode.INVALID_EVENT)
        data = dict(event.data)
        # A null one claims nothing (any serialised TelemetryEvent has it), so it is not counted.
        if event.type == CLOUDEVENT_TYPE_TELEMETRY and data.pop(_PAYLOAD_REF, None) is not None:
            dropped[_PAYLOAD_REF] = dropped.get(_PAYLOAD_REF, 0) + 1

        def text(name: str) -> str | None:
            value = data.get(name)
            return value if isinstance(value, str) else None

        # Claims are checked on the raw data before schema validation; a mismatch is a 403 for
        # the whole request (raised out of the loop), not a per-item rejection.
        claims = om.Claims(text("customer_id"), text("source_id"), text("cloud"))
        for name in ("customer_id", "source_id", "cloud"):
            if name in data and not isinstance(data[name], str):
                raise om.MappingError(ReasonCode.INVALID_EVENT)
        scope = resolve_scope(producer, claims)
        data.update(cloud=scope.cloud, customer_id=scope.customer_id, source_id=scope.source_id)

        # Read only after scope resolution, from the envelope extension, never from ``data``.
        event_cost_center = sanitize_cost_center(
            (event.model_extra or {}).get(COST_CENTER_EXTENSION)
        )
        try:
            if event.type == CLOUDEVENT_TYPE_TELEMETRY:
                data["ingestion_time"] = received_at
                telemetry = TelemetryEvent.model_validate(data)
                message = self._telemetry_message(
                    producer, scope, telemetry, received_at, event_cost_center
                )
                return message, scope, telemetry
            if data.get("observation_source") not in (None, producer.sources[scope.source_id]):
                # Source authority failure: one bad item must not block the batch (#169).
                raise om.MappingError(ReasonCode.OBSERVATION_SOURCE_MISMATCH)
            request_id = self._cost_request_id(event, data)
            self._merge_cost_center_tag(data, event_cost_center)
            cost = CostRecord.model_validate(data)
        except ValidationError as exc:
            raise om.MappingError(ReasonCode.INVALID_EVENT) from exc
        tag = (cost.tags.root if cost.tags else {}).get(COST_CENTER_TAG)
        cost_center = sanitize_cost_center(getattr(tag, "root", tag)) or event_cost_center
        if cost.kind == "invoiced" and producer.sources[scope.source_id] != "billing":
            raise om.MappingError(ReasonCode.INVOICED_NOT_BILLING)
        message = self._message(
            producer,
            kind=HubMessageKind.COST,
            event_id=cost.cost_id.root,
            scope=scope,
            received_at=received_at,
            request_id=request_id,
            data=cost.model_dump(mode="json"),
            cost_center=cost_center,
        )
        return message, scope, None
