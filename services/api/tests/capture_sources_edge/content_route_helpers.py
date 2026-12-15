"""The real app around an ingest service with capture, for the PRP-111 item 2 route tests.

Synthetic data only; canaries come from the PRP-103 edge helpers, which also record them.
"""

from __future__ import annotations

import json
import secrets
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

import httpx
import pytest
from interaction_capture_edge import edge_helpers as h  # pyright: ignore[reportMissingImports]
from neurosphere_api.app import create_app
from neurosphere_api.ingest import InMemoryPublisher, ProducerRegistration, configure_ingest
from neurosphere_api.ingest.capture import EdgeCapture
from neurosphere_api.ingest.service import IngestService
from neurosphere_core.cloud import Settings
from neurosphere_core.payload import find_body_fields

JSON: Final = "application/json"
PREFIXES: Final = ("/api/v1/ingest", "/v1/ingest")
EVENT_ID: Final = "evt-content-1:interaction"
PART_NAMES: Final = ("prompt", "response", "system_instructions", "tool_input", "tool_output")
#: Every way capture can be off for the whole deployment (``edge_capture`` arguments).
OFF_MODES: Final[dict[str, dict[str, Any]]] = {
    "setting_off": {"setting": False},
    "retention_not_enabled": {"opt_in": False},
    "no_policy": {"policies": []},
    "not_approved": {"policies": [h.policy_doc(state="proposed", approved_audit_id=None)]},
}


@dataclass
class Edge:
    client: httpx.AsyncClient
    service: IngestService
    publisher: InMemoryPublisher
    producer: ProducerRegistration
    secret: str
    capture: EdgeCapture | None = None
    store: Any = None
    audit: Any = None

    async def post(
        self, route: str, body: Any, *, prefix: str = PREFIXES[0], **headers: str
    ) -> httpx.Response:
        content = body if isinstance(body, bytes) else json.dumps(body).encode()
        sent = {
            "content-type": JSON,
            "authorization": f"Bearer {self.producer.producer_id}.{self.secret}",
            **{name.replace("_", "-"): value for name, value in headers.items()},
        }
        return await self.client.post(prefix + route, content=content, headers=sent)

    @property
    def documents(self) -> list[dict[str, Any]]:
        return list(self.store.index_backend.documents.values())

    def snapshot(self) -> dict[str, Any]:
        assert self.capture is not None
        return self.capture.stats.snapshot()

    def assert_published_clean(self) -> None:
        """No published message names a body field or holds any generated value."""
        for message in self.publisher.messages:
            raw = message.to_bytes().decode()
            assert find_body_fields(json.loads(raw)) == []
            assert_no_issued(raw)

    def assert_nothing_stored(self) -> None:
        assert self.documents == []
        assert self.store.content_backend.blobs == {}


def assert_no_issued(text: str) -> None:
    for value in h.ISSUED:
        assert value not in text


async def make_edge(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    attach: bool = True,
    registration: dict[str, Any] | None = None,
    edge_cloud: str = "commercial",
    **capture_kwargs: Any,
) -> Edge:
    secret = secrets.token_urlsafe(24)  # fake, generated per test
    producer = h.producer(secret_sha256=h.hash_secret(secret), **(registration or {}))
    publisher = InMemoryPublisher()
    service = h.service(publisher, producer, edge_cloud=edge_cloud)
    app = create_app(Settings(env="local"))
    configure_ingest(app, service)
    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://edge.test")
    edge = Edge(client, service, publisher, producer, secret)
    if attach:
        capture, store, audit = await h.edge_capture(
            tmp_path, monkeypatch, cloud=edge_cloud, **capture_kwargs
        )
        service.attach_capture(capture)
        edge.capture, edge.store, edge.audit = capture, store, audit
    return edge


def event(event_id: str = EVENT_ID, **extra: Any) -> dict[str, Any]:
    data = h.telemetry_data(event_id, **{"domain_id": h.DOMAIN, "trace_id": h.TRACE, **extra})
    return h.ce(h.TELEMETRY_TYPE, data)


def envelope(texts: dict[str, str], **overrides: Any) -> dict[str, Any]:
    """What the SDK sends: no cloud and no source unless a test adds them."""
    return {
        "schema_version": "1.2.0",
        "event_id": EVENT_ID,
        "trace_id": h.TRACE,
        "occurred_at": "2026-11-25T11:59:00Z",
        "parts": [{"part": k, "text": v, "truncated": False} for k, v in texts.items()],
        **overrides,
    }


def push(texts: dict[str, str], **overrides: Any) -> dict[str, Any]:
    return {"event": event(), "content": envelope(texts, **overrides)}
