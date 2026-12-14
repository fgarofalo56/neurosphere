"""Runner-built ``EventSink`` (PRP-117): telemetry through the ingest API as ONE producer.

Pattern: ``ingestion/gateway_poll`` (CloudEvents batch POST with ``Bearer <producer>.<secret>``).
Built only for descriptors with ``emits_events``. Each event is validated as ``TelemetryEvent``,
must belong to the config's customer, cloud and ``domain_ids``, and may not carry a content
pointer (content capture is off, PRP-103). Events are buffered and posted by ``flush`` (the
runner calls it once per run, before it writes status), in bounded batches.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Final, Protocol

import httpx
from neurosphere_contracts.telemetry.v1.telemetry_event import TelemetryEvent
from neurosphere_core.errors import DependencyTransientError, InvalidSchemaError
from neurosphere_core.payload import CLOUDEVENT_TYPE_TELEMETRY
from pydantic import ValidationError

from neurosphere_workers.connector_runner.lease import LeaseHandle
from neurosphere_workers.connector_runner.tenancy import TenancyGuard

__all__ = ["EVENT_INVALID", "INGEST_FAILED", "EventPoster", "IngestPoster", "RunnerEventSink"]

EVENT_INVALID: Final = "event_invalid"
INGEST_FAILED: Final = "ingest_failed"
BATCH_SIZE: Final = 100
MAX_BUFFERED: Final = 5000
_INGEST_PATH: Final = "/api/v1/ingest/events"
_BATCH_MEDIA_TYPE: Final = "application/cloudevents-batch+json"


class EventPoster(Protocol):
    async def post(self, events: Sequence[Mapping[str, Any]]) -> int: ...


class IngestPoster:
    """POSTs CloudEvents batches to the ingest API. Holds the producer secret, logs nothing."""

    def __init__(
        self, client: httpx.AsyncClient, *, base_url: str, producer_id: str, secret: str
    ) -> None:
        self._client = client
        self._url = base_url.rstrip("/") + _INGEST_PATH
        self._authorization = f"Bearer {producer_id}.{secret}"

    def __repr__(self) -> str:
        return "IngestPoster(...)"

    async def post(self, events: Sequence[Mapping[str, Any]]) -> int:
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
            raise DependencyTransientError(reason=INGEST_FAILED) from None
        if response.status_code != 202:
            raise DependencyTransientError(reason=INGEST_FAILED)
        try:
            body = response.json()
            accepted = int(body.get("accepted", 0))
        except (ValueError, AttributeError, TypeError):
            return len(events)  # an unreadable body of a 202: nothing says anything was refused
        return max(0, min(accepted, len(events)))


def _invalid() -> InvalidSchemaError:
    return InvalidSchemaError("the event is not valid", reason=EVENT_INVALID)


class RunnerEventSink:
    def __init__(
        self, *, poster: EventPoster, guard: TenancyGuard, handle: LeaseHandle, connector_kind: str
    ) -> None:
        self._poster = poster
        self._guard = guard
        self._handle = handle
        self._source = f"neurosphere/connector/{connector_kind}"
        self._buffer: list[dict[str, Any]] = []
        self.posted = 0
        #: Events the ingest API refused (a permanent validation refusal, never re-sent).
        self.rejected = 0

    async def emit(self, event: Mapping[str, object]) -> None:
        try:
            parsed = TelemetryEvent.model_validate(dict(event))
        except ValidationError:
            raise _invalid() from None
        if parsed.payload_ref is not None or len(self._buffer) >= MAX_BUFFERED:
            raise _invalid()
        self._guard.check_customer_cloud(parsed.customer_id.root, parsed.cloud)
        if parsed.domain_id is not None:
            self._guard.check_domain(parsed.domain_id.root)
        data = parsed.model_dump(mode="json", exclude_none=True)
        self._buffer.append(
            {
                "specversion": "1.0",
                "id": data["event_id"],
                "source": self._source,
                "type": CLOUDEVENT_TYPE_TELEMETRY,
                "datacontenttype": "application/json",
                "data": data,
            }
        )

    async def flush(self) -> None:
        """Post the buffer. A lost lease posts nothing (events replay safely on the next run)."""
        while self._buffer:
            self._handle.ensure()
            batch, self._buffer = self._buffer[:BATCH_SIZE], self._buffer[BATCH_SIZE:]
            accepted = max(0, min(await self._poster.post(batch), len(batch)))
            self.posted += accepted
            self.rejected += len(batch) - accepted
