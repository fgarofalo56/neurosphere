"""Fakes for the gateway content capture tests. Synthetic data; every canary and
credential-shaped value is built at runtime."""

from __future__ import annotations

import asyncio
import json
import logging
import secrets
from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, Protocol

import httpx
import pytest
from neurosphere_connector import CoverageReport, FreshnessReport
from neurosphere_connector_azure_monitor import (
    CaptureAuthorization,
    GatewayContent,
    GatewayContentResult,
    MonitorSource,
    PollBounds,
    PollResult,
    content_template,
)
from neurosphere_core.errors import RateLimitedError
from neurosphere_core.gateway import GatewayRegistration, InMemoryGatewayStore, gateway_id_for
from neurosphere_workers.ingestion.gateway_poll import (
    GatewayPoller,
    GatewayPollSettings,
    IngestClient,
    MonitorPort,
)

NOW = datetime(2026, 10, 29, 10, 30, tzinfo=UTC)
START = NOW - timedelta(minutes=30)
END = NOW - timedelta(minutes=10)
CUSTOMER = "synthco"
DOMAIN = "dom-1"
SOURCE = "apim-gateway-poll"
WORKSPACE = "11111111-1111-1111-1111-111111111111"
GUID = "3f2504e0-4f89-41d3-9a0c-0305e82c3301"
FAKE_SECRET = "local-only-fake-gateway-poll-secret"  # noqa: S105 - fake test value
EVENTS, SCOPE, INTERACTIONS = "events", "capture-scope", "interactions"
ALLOWED: dict[str, Any] = {
    "allowed": True,
    "parts": ["prompt", "response"],
    "max_part_chars": 8192,
    "capture_policy_version": 4,
    "cache_ttl_seconds": 60,
}
DENIED: dict[str, Any] = {
    "allowed": False,
    "parts": [],
    "max_part_chars": 0,
    "capture_policy_version": None,
    "cache_ttl_seconds": 60,
}


def canary() -> str:
    return "nscanary" + secrets.token_hex(8)


def gateway_row(correlation_id: str, at: str = "2026-10-29T10:05:00Z") -> dict[str, Any]:
    return {
        "source_kind": "apim_gateway",
        "source_id": WORKSPACE,
        "TimeGenerated": at,
        "CorrelationId": correlation_id,
        "IsRequestSuccess": True,
        "ModelName": "gpt-4o",
    }


def mcp_row(correlation_id: str) -> dict[str, Any]:
    return {
        "source_kind": "apim_mcp",
        "source_id": WORKSPACE,
        "TimeGenerated": "2026-10-29T10:05:00Z",
        "CorrelationId": correlation_id,
        "ToolName": "lookup",
    }


def poll_result(records: list[dict[str, Any]], *, end: datetime = END) -> PollResult:
    return PollResult(
        records=records,
        next_watermark=end,
        partial=False,
        pages_used=1,
        page_budget=4,
        requests_made=2,
        coverage=CoverageReport(expected_sources=2, answered_sources=2, partial=False),
        freshness=FreshnessReport(lag_ms=60_000),
    )


class PollOnlyConnector:
    """A ``MonitorPort`` without the optional content side."""

    def __init__(self, result: PollResult) -> None:
        self.result = result
        self.closed = 0

    async def poll(
        self, sources: Sequence[MonitorSource], *, watermark: datetime | None = None
    ) -> PollResult:
        return self.result

    async def close(self) -> None:
        self.closed += 1


class ContentConnector(PollOnlyConnector):
    """Also serves message content, and records every content query."""

    def __init__(self, result: PollResult, content: GatewayContentResult | Exception) -> None:
        super().__init__(result)
        self.content = content
        self.queries: list[str] = []
        self.windows: list[tuple[datetime, datetime]] = []

    async def read_gateway_content(
        self,
        workspace_id: str,
        authorization: CaptureAuthorization,
        *,
        start: datetime,
        end: datetime,
    ) -> GatewayContentResult:
        assert workspace_id == WORKSPACE
        assert self.closed == 0  # the connector that polled, before it is closed
        self.queries.append(content_template(authorization))
        self.windows.append((start, end))
        if isinstance(self.content, Exception):
            raise self.content
        return self.content


class Throttle(Protocol):
    """What the edge's per-producer limiter needs: ``acquire`` raises ``RateLimitedError``."""

    def acquire(self, key: str) -> None: ...


class FakeEdge:
    """The three producer routes. ``calls`` keeps every request in order, as (route, body)."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, Any]] = []
        self.raw: list[str] = []
        self.scope: Any = ALLOWED
        self.scope_status = 200
        self.capture = "captured"
        #: Statuses of successive posts per route (202 when used up); an exception is raised.
        self.script: dict[str, list[int | Exception]] = {}
        #: ``Retry-After`` sent with a scripted 429 (``None``: no header).
        self.retry_after: str | None = "1"
        self.after: Callable[[str], None] | None = None
        #: Runs before every request (the real token bucket in the pacing tests).
        self.limiter: Throttle | None = None
        #: Routes whose next request never answers.
        self.hang: list[str] = []
        #: Every 429 the edge answered, by route.
        self.refused: list[str] = []
        #: Every answered request, in order, as (route, body, status).
        self.answered: list[tuple[str, Any, int]] = []

    async def handler(self, request: httpx.Request) -> httpx.Response:
        route = request.url.path.removeprefix("/api/v1/ingest/")
        body = json.loads(request.content)
        assert request.headers["authorization"].endswith(FAKE_SECRET)
        batch = "application/cloudevents-batch+json"
        assert request.headers["content-type"] == (batch if route == EVENTS else "application/json")
        self.calls.append((route, body))
        self.raw.append(request.content.decode("utf-8"))
        if route in self.hang:
            self.hang.remove(route)
            await asyncio.Event().wait()  # cancelled by the poller's timeout
        response = self._answer(route, body)
        if self.after is not None:
            self.after(route)
        if response.status_code == 429:
            self.refused.append(route)
        self.answered.append((route, body, response.status_code))
        return response

    def _answer(self, route: str, body: Any) -> httpx.Response:
        if self.limiter is not None:
            try:
                self.limiter.acquire("apim-gateway-poll")
            except RateLimitedError as exc:
                headers = {"Retry-After": str(exc.retry_after_seconds)}
                return httpx.Response(429, json={"error": "throttled"}, headers=headers)
        if route == SCOPE:
            if isinstance(self.scope, bytes):
                return httpx.Response(self.scope_status, content=self.scope)
            return httpx.Response(self.scope_status, json=self.scope)
        script = self.script.get(route)
        status = script.pop(0) if script else 202
        if isinstance(status, Exception):
            raise status
        if status == 429 and self.retry_after is not None:
            return httpx.Response(
                429, json={"error": "scripted"}, headers={"Retry-After": self.retry_after}
            )
        if status != 202:
            return httpx.Response(status, json={"error": "scripted"})
        if route == INTERACTIONS:
            return httpx.Response(202, json={"accepted": 1, "capture": self.capture})
        return httpx.Response(202, json={"accepted": len(body), "rejected": []})

    def bodies(self, route: str) -> list[Any]:
        return [body for name, body in self.calls if name == route]

    @property
    def routes(self) -> list[str]:
        return [name for name, _body in self.calls]

    @property
    def batch_ids(self) -> list[list[str]]:
        return [[event["id"] for event in batch] for batch in self.bodies(EVENTS)]

    @property
    def wire(self) -> str:
        return " ".join(self.raw)


class CaptureRig:
    """A poller with capture on (unless told otherwise), wired to fakes."""

    def __init__(
        self,
        connector: PollOnlyConnector,
        *,
        cloud: Literal["commercial", "government"] = "commercial",
        capture_enabled: bool = True,
        allow_unverified_government: bool = False,
        **settings: Any,
    ) -> None:
        self.connector = connector
        self.edge = FakeEdge()
        self.store = InMemoryGatewayStore()
        self.cloud: Literal["commercial", "government"] = cloud
        self.now = NOW
        #: Monotonic seconds shared by the poller's pacing and deadline (and a test's limiter);
        #: only ``sleep`` moves it, so no test ever waits.
        self.mono = 0.0
        self.sleeps: list[float] = []
        self.poller = GatewayPoller(
            store=self.store,
            ingest=IngestClient(
                httpx.AsyncClient(transport=httpx.MockTransport(self.edge.handler)),
                base_url="http://127.0.0.1:8000",
                producer_id="apim-gateway-poll",
                secret=FAKE_SECRET,
            ),
            settings=GatewayPollSettings(
                domain_ids=DOMAIN,
                capture_enabled=capture_enabled,
                allow_unverified_government=allow_unverified_government,
                **settings,
            ),
            customer_id=CUSTOMER,
            domain_ids=[DOMAIN],
            cloud=cloud,
            connector_factory=self._factory,
            clock=self._clock,
            monotonic=self.monotonic,
            sleep=self._sleep,
        )

    def _clock(self) -> datetime:
        return self.now

    def monotonic(self) -> float:
        return self.mono

    async def _sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.mono += seconds

    def _factory(self, cloud: str, bounds: PollBounds) -> MonitorPort:
        return self.connector

    async def run(self) -> GatewayRegistration:
        """Register the gateway, tick once and return the stored registration."""
        arm_id = (
            "/subscriptions/22222222-2222-2222-2222-222222222222/resourceGroups/rg-demo"
            "/providers/Microsoft.ApiManagement/service/apim-demo"
        )
        created = await self.store.create(
            GatewayRegistration(
                id=gateway_id_for(CUSTOMER, DOMAIN, arm_id),
                customer_id=CUSTOMER,
                domain_id=DOMAIN,
                cloud=self.cloud,
                arm_resource_id=arm_id,
                name="apim-demo",
                tier="standard_v2",
                workspace_id=WORKSPACE,
                poll_watermark=START,
                created_at=START,
                updated_at=START,
                registered_by="operator-1",
            )
        )
        await self.poller.tick()
        stored = await self.store.get(CUSTOMER, DOMAIN, created.id)
        assert stored is not None
        return stored


def exchange(
    correlation_id: str = GUID, *, prompt: str | None = "hello", response: str | None = "world"
) -> GatewayContent:
    return GatewayContent(correlation_id, prompt=prompt, response=response)


def content_rig(
    *items: GatewayContent,
    records: list[dict[str, Any]] | None = None,
    capture_enabled: bool = True,
    **settings: Any,
) -> tuple[CaptureRig, ContentConnector]:
    """``records`` defaults to one gateway row per item plus one without content."""
    if records is None:
        records = [*(gateway_row(i.correlation_id) for i in items), gateway_row("corr-plain")]
    connector = ContentConnector(poll_result(records), GatewayContentResult(items=items))
    return CaptureRig(connector, capture_enabled=capture_enabled, **settings), connector


def counts(caplog: pytest.LogCaptureFixture) -> dict[str, int]:
    """The capture counts of the tick, from the one log line that carries them."""
    (line,) = [r for r in caplog.records if getattr(r, "event", None) == "gateway_poll.capture"]
    return dict(line.__dict__["capture"])


def log_text(caplog: pytest.LogCaptureFixture) -> str:
    """Everything in every record, extras and exception info included."""
    formatter = logging.Formatter()
    return " ".join(formatter.format(r) + repr(r.__dict__) for r in caplog.records)
