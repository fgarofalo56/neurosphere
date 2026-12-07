from __future__ import annotations

import asyncio
import secrets
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

import httpx
import pytest
from neurosphere_api.app import create_app
from neurosphere_api.ingest import (
    IngestSettings,
    InMemoryPublisher,
    ProducerRegistration,
    StaticProducerRegistry,
    build_service,
    configure_ingest,
    hash_secret,
)
from neurosphere_api.ingest.service import IngestService
from neurosphere_core.cloud import Settings
from neurosphere_core.payload import HubMessage

CUSTOMER = "cust-synthetic"
SOURCE = "src-synthetic"
PRODUCER = "prod-synthetic"
TRACE = "0af7651916cd43dd8448eb211c80319c"
TRACES_URL = "/api/v1/ingest/otlp/traces"
JSON_HEADERS = {"content-type": "application/json"}


class GatedPublisher(InMemoryPublisher):
    """Holds every publish until ``release`` is set, so requests stay in flight on demand."""

    def __init__(self) -> None:
        super().__init__()
        self.release = asyncio.Event()
        self.entered = 0

    async def publish(self, messages: Sequence[HubMessage]) -> None:
        self.entered += 1
        await self.release.wait()
        await super().publish(messages)


@dataclass
class AsyncHarness:
    client: httpx.AsyncClient
    publisher: GatedPublisher
    service: IngestService
    secret: str

    @property
    def auth(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {PRODUCER}.{self.secret}"}

    async def post_trace(self, span_id: str = "b7ad6b7169203331") -> httpx.Response:
        return await self.client.post(
            TRACES_URL, content=traces_body(span_id), headers={**JSON_HEADERS, **self.auth}
        )


def traces_body(span_id: str) -> str:
    return (
        '{"resourceSpans":[{"resource":{"attributes":[]},"scopeSpans":[{"scope":{"name":"s"},'
        '"spans":[{"traceId":"' + TRACE + '","spanId":"' + span_id + '","parentSpanId":"",'
        '"name":"chat synthetic","status":{"code":1},"attributes":[],'
        '"startTimeUnixNano":"1700000000000000000","endTimeUnixNano":"1700000000250000000"}]}]}]}'
    )


@pytest.fixture
def make_async_harness() -> Callable[..., AsyncHarness]:
    def build(*, ingest: IngestSettings | None = None) -> AsyncHarness:
        secret = secrets.token_urlsafe(24)  # fake, generated per test
        settings = Settings(env="local")
        registration_fields: dict[str, Any] = {
            "producer_id": PRODUCER,
            "secret_sha256": hash_secret(secret),
            "customer_id": CUSTOMER,
            "cloud": "commercial",
            "sources": {SOURCE: "application"},
        }
        publisher = GatedPublisher()
        service = build_service(
            settings,
            ingest or IngestSettings(),
            publisher,
            registry=StaticProducerRegistry([ProducerRegistration(**registration_fields)]),
        )
        app = create_app(settings)
        configure_ingest(app, service)
        client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://edge.test"
        )
        return AsyncHarness(client, publisher, service, secret)

    return build
