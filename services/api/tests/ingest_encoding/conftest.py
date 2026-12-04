from __future__ import annotations

import json
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import pytest
from fastapi.testclient import TestClient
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
from neurosphere_core.cloud import Settings
from neurosphere_core.payload import CLOUDEVENT_TYPE_TELEMETRY

CUSTOMER = "cust-synthetic"
SOURCE = "src-synthetic"
PRODUCER = "prod-synthetic"
TRACE = "0af7651916cd43dd8448eb211c80319c"


@dataclass
class Harness:
    client: TestClient
    publisher: InMemoryPublisher
    secret: str

    @property
    def auth(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {PRODUCER}.{self.secret}"}


@pytest.fixture
def make_harness() -> Callable[..., Harness]:
    def build(*, ingest: IngestSettings | None = None) -> Harness:
        secret = secrets.token_urlsafe(24)  # fake, generated per test
        settings = Settings(env="local")
        publisher = InMemoryPublisher()
        registration: dict[str, Any] = {
            "producer_id": PRODUCER,
            "secret_sha256": hash_secret(secret),
            "customer_id": CUSTOMER,
            "cloud": "commercial",
            "sources": {SOURCE: "application"},
        }
        service = build_service(
            settings,
            ingest or IngestSettings(),
            publisher,
            registry=StaticProducerRegistry([ProducerRegistration(**registration)]),
        )
        app = create_app(settings)
        configure_ingest(app, service)
        return Harness(TestClient(app), publisher, secret)

    return build


@pytest.fixture
def harness(make_harness: Callable[..., Harness]) -> Harness:
    return make_harness()


JSON = "application/json"
STRUCTURED = "application/cloudevents+json"
TRACES = "/api/v1/ingest/otlp/traces"
METRICS = "/api/v1/ingest/otlp/metrics"
EVENTS = "/api/v1/ingest/events"


def traces_body() -> bytes:
    span = {
        "traceId": TRACE,
        "spanId": "b7ad6b7169203331",
        "parentSpanId": "",
        "name": "chat synthetic",
        "status": {"code": 1},
        "attributes": [],
        "startTimeUnixNano": "1700000000000000000",
        "endTimeUnixNano": "1700000000250000000",
    }
    doc = {
        "resourceSpans": [
            {"resource": {"attributes": []}, "scopeSpans": [{"scope": {}, "spans": [span]}]}
        ]
    }
    return json.dumps(doc).encode()


def metrics_body() -> bytes:
    return json.dumps({"resourceMetrics": []}).encode()


def event_body() -> bytes:
    event: dict[str, Any] = {
        "specversion": "1.0",
        "id": "ce-1",
        "source": "synthetic/producer",
        "type": CLOUDEVENT_TYPE_TELEMETRY,
        "datacontenttype": "application/json",
        "data": {
            "schema_version": "1.0.0",
            "event_id": "evt-1",
            "event_time": "2026-01-01T00:00:00Z",
            "cloud": "commercial",
            "customer_id": CUSTOMER,
            "source_id": SOURCE,
            "request_id": "req-9",
        },
    }
    return json.dumps(event).encode()


def post(h: Harness, path: str, body: bytes, ctype: str, encoding: str | None):
    headers = {"content-type": ctype, **h.auth}
    if encoding is not None:
        headers["content-encoding"] = encoding
    return h.client.post(path, content=body, headers=headers)
