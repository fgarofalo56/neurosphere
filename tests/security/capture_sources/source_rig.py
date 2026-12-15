"""Shared rig for the PRP-111 item 6 negative suite: the three capture sources (synthetic only).

Every scenario drives the real API app (``create_app``) in process through ``httpx`` with the real
``IngestService``, ``EdgeCapture``, matcher, ``CapturePipeline``, in-memory interaction store
(``LocalFileKeyWrapper`` under ``tmp_path``) and audit repository (its seal runs the metadata-only
content guard). The three sources:

* ``sdk``: the real ``neurosphere_agent.capture.capture_interaction``, whose HTTP client is given
  an ``httpx.ASGITransport`` around that app (recorded, so the wire can be searched);
* ``otlp_tool``: OTLP spans with the GenAI tool call attributes and a valid
  ``neurosphere.domain_id`` resource attribute;
* ``gateway``: ``/interactions`` pairs shaped as the gateway poller sends them (an event without
  a trace id, an envelope whose trace id is derived from the correlation id), from a producer
  whose source is registered as ``gateway``. The poller itself is not imported.

Helpers are COPIED from ``tests/security/capture_guards/guard_helpers.py`` and
``services/api/tests/{interaction_capture_edge,capture_sources_edge}`` rather than imported:
same-named test packages shadow each other in one pytest session.

Canaries are ``nscanary`` plus lowercase hex (dashed UUIDs and ``NSCANARY-`` forms are treated
as secrets by the detectors and would make a test pass for the wrong reason). Every
credential-shaped value is assembled at runtime from fragments and fresh randomness: gitleaks and
``.githooks`` fingerprint literals. No assertion message ever carries a generated value.
"""

from __future__ import annotations

import asyncio
import base64
import functools
import hashlib
import json
import logging
import secrets
import string
import traceback
from collections.abc import AsyncIterator, Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Final

import httpx
import neurosphere_agent as ns_agent
import pytest
from azure.core.exceptions import ResourceExistsError, ResourceNotFoundError
from neurosphere_agent import _client as agent_client
from neurosphere_agent.capture import (
    CaptureOptions,
    CaptureOutcome,
    capture_interaction,
    configure,
)
from neurosphere_agent.capture import counters as agent_counters
from neurosphere_api.app import create_app
from neurosphere_api.ingest import (
    IngestSettings,
    InMemoryPublisher,
    ProducerRegistration,
    StaticProducerRegistry,
    configure_ingest,
    hash_secret,
)
from neurosphere_api.ingest.auth import RegisteredCredentialAuthenticator
from neurosphere_api.ingest.capture import EdgeCapture, domain_audit_writer
from neurosphere_api.ingest.content_mapping import TOOL_INPUT_ATTRIBUTES, TOOL_OUTPUT_ATTRIBUTES
from neurosphere_api.ingest.limits import TokenBucketLimiter
from neurosphere_api.ingest.service import IngestService
from neurosphere_contracts.audit.v1.audit_record import AuditRecord
from neurosphere_core.audit import AuditDraft, AuditRepository, InMemoryAuditStore
from neurosphere_core.audit.chains import domain_audit_chain_id
from neurosphere_core.classification import DEFAULT_SET_VERSION
from neurosphere_core.cloud import Settings
from neurosphere_core.crypto import KeyWrapper, LocalFileKeyWrapper, WrappedKey
from neurosphere_core.interactions import (
    CaptureMatcher,
    CapturePipeline,
    InMemoryCapturePolicyStore,
    InMemoryInteractionStore,
    parse_capture_policy,
)
from neurosphere_core.lifecycle.policy import PolicyState, load_policy
from neurosphere_core.payload import HubMessage
from neurosphere_workers.ingestion.fakes import (
    FakeArchiveSink,
    FakeLedgerSink,
    FakeMarkerStore,
    FakeQuarantineSink,
    FakeWatermarkStore,
)
from neurosphere_workers.ingestion.models import BatchResult, RawMessage
from neurosphere_workers.ingestion.pipeline import PipelineDeps, process_batch
from neurosphere_workers.ingestion.settings import IngestionSettings

CUSTOMER: Final = "cust-sources"
SOURCE: Final = "src-sources"
OTHER_SOURCE: Final = "src-sources-other"
PRODUCER: Final = "prod-sources"
POLICY_ID: Final = "sources-capture"
POLICY_VERSION: Final = 3
FIXED_NOW: Final = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)
EVENT_TIME: Final = "2026-12-15T11:59:00Z"
TELEMETRY_TYPE: Final = "com.neurosphere.telemetry.v1"
STRUCTURED: Final = "application/cloudevents+json"
JSON_TYPE: Final = "application/json"
ROUTE_PREFIX: Final = "/api/v1/ingest"
BASE_URL: Final = "https://edge.sources.test"
CAPTURE_MODES: Final = ("capture_on", "capture_off")
SOURCES: Final = ("sdk", "otlp_tool", "gateway")
#: How the producer's source is registered for each capture source.
SOURCE_KIND: Final = {"sdk": "application", "otlp_tool": "application", "gateway": "gateway"}
#: The parts each source sends (the policy allows all four).
POLICY_PARTS: Final = ["prompt", "response", "tool_input", "tool_output"]
KEK_URIS: Final = {
    "commercial": "https://sources-kv.vault.azure.net/keys/ns-content-kek",
    "government": "https://sources-kv.vault.usgovcloudapi.net/keys/ns-content-kek",
}
(TOOL_ARGUMENTS,) = TOOL_INPUT_ATTRIBUTES
(TOOL_RESULT,) = TOOL_OUTPUT_ATTRIBUTES

_ALNUM: Final = string.ascii_letters + string.digits
#: First characters of a credential kept in the probes (see ``Issued.probes``).
CREDENTIAL_PREFIX_CHARS: Final = 12


def domain_of(cloud: str = "commercial", customer: str = CUSTOMER, name: str = "support") -> str:
    return f"{cloud}:{customer}:neurosphere:domain:{name}"


DOMAIN: Final = domain_of()
OTHER_DOMAIN: Final = domain_of(name="sales")


def chain_of(domain: str) -> str:
    return domain_audit_chain_id(CUSTOMER, domain)


def trace_hex() -> str:
    return secrets.token_hex(16)


def span_hex() -> str:
    return secrets.token_hex(8)


# --- generated values -----------------------------------------------------------------------------


@dataclass
class Issued:
    """Every canary and credential-shaped value one scenario generated (the leak checks)."""

    values: list[str] = field(default_factory=list[str], repr=False)
    credentials: list[str] = field(default_factory=list[str], repr=False)

    def canary(self) -> str:
        return self._keep("nscanary" + secrets.token_hex(8))

    def credential(self) -> str:
        """A GitHub-token-shaped value (the detectors redact it), built from fragments."""
        body = list("".join(secrets.choice(_ALNUM) for _ in range(36)))
        body[0], body[1], body[2] = "Q", "q", "7"
        value = self._keep("gh" + "p_" + "".join(body))
        self.credentials.append(value)
        return value

    def keep_credential(self, value: str) -> str:
        """Record a credential-shaped value built elsewhere (the long labelled values)."""
        self.credentials.append(self._keep(value))
        return value

    def _keep(self, value: str) -> str:
        self.values.append(value)
        return value

    def probes(self) -> list[str]:
        """Every value plus a prefix of each credential (no hash or prefix may leak either).

        The prefix is the fixed 7-character token head plus 5 random alphanumerics; ids, hashes
        and timestamps never contain an underscore followed by such a mixed-case run.
        """
        return [*self.values, *(value[:CREDENTIAL_PREFIX_CHARS] for value in self.credentials)]


def _encoded_forms(value: str) -> list[str]:
    """The value, its sha256 hex, and its standard and URL-safe base64 (padded and not)."""
    raw = value.encode()
    forms = [value, hashlib.sha256(raw).hexdigest()]
    for encoded in (base64.b64encode(raw), base64.urlsafe_b64encode(raw)):
        text = encoded.decode("ascii")
        forms.extend([text, text.rstrip("=")])
    return forms


def leaked(text: str, values: Iterable[str]) -> list[str]:
    """The generated values that appear in ``text`` as-is, hashed or base64-encoded."""
    return [value for value in values if any(form in text for form in _encoded_forms(value))]


def assert_no_leak(text: str, values: Iterable[str], where: str) -> None:
    hits = leaked(text, values)
    # The count only: a failing run must not echo the generated values either.
    assert hits == [], f"{len(hits)} generated value(s) reached {where}"


# --- policy and edge ------------------------------------------------------------------------------


def retention(*, opt_in: bool = True) -> PolicyState:
    return load_policy(
        {
            "policy_version": "v1",
            "rules": [
                {
                    "data_class": "telemetry_event",
                    "min_retention_days": 0,
                    "max_retention_days": 30,
                },
                {
                    "data_class": "interaction_content",
                    "min_retention_days": 0,
                    "max_retention_days": 90,
                },
            ],
            "retain_prompt_response_bodies": opt_in,
        }
    )


def policy_doc(**overrides: Any) -> dict[str, Any]:
    doc: dict[str, Any] = {
        "schema_version": "1.2.0",
        "capture_policy_id": POLICY_ID,
        "version": POLICY_VERSION,
        "previous_version": POLICY_VERSION - 1,
        "display_name": "Capture sources suite",
        "cloud": "commercial",
        "customer_id": CUSTOMER,
        "domain_id": DOMAIN,
        "source_ids": [SOURCE],
        "parts": list(POLICY_PARTS),
        "detector_set_version": DEFAULT_SET_VERSION,
        "customer_dictionary_ids": [],
        "redaction_mode": "redact_all_detections",
        "kept_categories": [],
        "sampling": {"rate": 1.0, "max_per_minute": 600},
        "max_part_chars": 8192,
        "retention_class": "interaction_default",
        "retention_days": 30,
        "state": "active",
        "approved_intent_id": "6b3d0e1f-2a47-4c58-9d61-7e8f9a0b1c2d",
        "approved_audit_id": "c4e5f607-1829-4a3b-8c4d-5e6f7a8b9c0d",
        "effective_from": "2026-12-01T08:00:00Z",
    }
    doc.update(overrides)
    return doc


def government_policy(**overrides: Any) -> dict[str, Any]:
    return policy_doc(cloud="government", domain_id=domain_of("government"), **overrides)


class ToggleWrapper:
    """A real local key wrapper that can be told to fail (the injected key-wrap failure)."""

    def __init__(self, inner: KeyWrapper) -> None:
        self._inner = inner
        self.fail = False

    @property
    def key_id(self) -> str:
        return self._inner.key_id

    async def wrap(self, data_key: bytes) -> WrappedKey:
        if self.fail:
            raise RuntimeError("injected key wrap failure")
        return await self._inner.wrap(data_key)

    async def unwrap(self, wrapped: WrappedKey) -> bytes:
        return await self._inner.unwrap(wrapped)


class RecordingAudit(AuditRepository):
    """The real repository (seal runs the content guard) that also keeps every draft."""

    def __init__(self) -> None:
        super().__init__(InMemoryAuditStore(), clock=lambda: FIXED_NOW)
        self.drafts: list[tuple[str, AuditDraft]] = []

    async def append(self, chain_id: str, draft: AuditDraft) -> Any:
        self.drafts.append((chain_id, draft))
        return await super().append(chain_id, draft)


class RecordingTransport(httpx.AsyncBaseTransport):
    """Passes every request to ``inner`` and keeps its path and body (what is on the wire)."""

    def __init__(self, inner: httpx.AsyncBaseTransport) -> None:
        self._inner = inner
        self.requests: list[tuple[str, bytes]] = []

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        body = await request.aread()
        self.requests.append((request.url.path, body))
        return await self._inner.handle_async_request(request)


@dataclass(repr=False)
class Edge:
    """The real app around an ingest service with capture attached."""

    app: Any
    client: httpx.AsyncClient
    service: IngestService
    publisher: InMemoryPublisher
    producer: ProducerRegistration
    secret: str
    capture: EdgeCapture
    store: InMemoryInteractionStore
    audit: RecordingAudit
    wrapper: ToggleWrapper
    cloud: str
    domain: str
    responses: list[str] = field(default_factory=list[str])
    wire: RecordingTransport | None = None

    def bind(self) -> None:
        """Point the shared app at this edge's ingest service."""
        configure_ingest(self.app, self.service)

    @property
    def token(self) -> str:
        return f"{self.producer.producer_id}.{self.secret}"

    async def post(self, route: str, body: Any, *, content_type: str = JSON_TYPE) -> httpx.Response:
        content = body if isinstance(body, bytes) else json.dumps(body).encode()
        headers = {"content-type": content_type, "authorization": f"Bearer {self.token}"}
        self.bind()
        response = await self.client.post(ROUTE_PREFIX + route, content=content, headers=headers)
        self.responses.append(response.text)
        return response

    @property
    def messages(self) -> list[HubMessage]:
        return list(self.publisher.messages)

    @property
    def published(self) -> list[bytes]:
        return [m.to_bytes() for m in self.publisher.messages]

    @property
    def documents(self) -> list[dict[str, Any]]:
        return list(self.store.index_backend.documents.values())

    @property
    def blobs(self) -> dict[str, bytes]:
        return dict(self.store.content_backend.blobs)

    def snapshot(self) -> dict[str, Any]:
        return self.capture.stats.snapshot()

    async def stored_contents(self) -> list[str]:
        """Every stored content, decrypted (JSON text), in index order."""
        out: list[str] = []
        for doc in self.documents:
            if doc.get("content_ref") is None:
                continue
            content = await self.store.read_content(doc["customer_id"], doc["domain_id"], doc["id"])
            out.append(content.model_dump_json())
        return out

    async def audit_records(self) -> list[AuditRecord]:
        return await self.audit.read_range(chain_of(self.domain))

    def wire_text(self) -> str:
        if self.wire is None:
            return ""
        return "\n".join(body.decode("utf-8", "replace") for _path, body in self.wire.requests)


@functools.cache
def shared_app() -> Any:
    """One app for the session (building one takes about half a second). Only its
    ``app.state.ingest_service`` differs between edges, and every request binds its own first."""
    return create_app(Settings(env="local"))


async def make_edge(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    kind: str = "application",
    capture_on: bool = True,
    cloud: str = "commercial",
    policies: list[dict[str, Any]] | None = None,
    sources: Mapping[str, str] | None = None,
) -> Edge:
    """``policies`` default to one approved active policy for ``SOURCE`` in ``cloud``."""
    monkeypatch.setenv("NS_ENV", "local")
    secret = secrets.token_urlsafe(24)  # fake, generated per test
    producer = ProducerRegistration.model_validate(
        {
            "producer_id": PRODUCER,
            "secret_sha256": hash_secret(secret),
            "customer_id": CUSTOMER,
            "cloud": cloud,
            "sources": dict(sources) if sources is not None else {SOURCE: kind},
        }
    )
    publisher = InMemoryPublisher()
    service = IngestService(
        settings=IngestSettings(),
        edge_cloud=cloud,
        authenticator=RegisteredCredentialAuthenticator(StaticProducerRegistry([producer])),
        publisher=publisher,
        limiter=TokenBucketLimiter(1000.0, 1000),
        now=lambda: FIXED_NOW,
    )
    wrapper = ToggleWrapper(LocalFileKeyWrapper(tmp_path / "sources-kek.bin"))
    store = InMemoryInteractionStore(wrapper, kek_uri=KEK_URIS[cloud], policy=retention())
    policy_store = InMemoryCapturePolicyStore()
    default = government_policy() if cloud == "government" else policy_doc()
    for doc in [default] if policies is None else policies:
        await policy_store.create(parse_capture_policy(doc))
    matcher = await CaptureMatcher.from_store(
        policy_store, setting_enabled=capture_on, retention=retention()
    )
    audit = RecordingAudit()
    capture = EdgeCapture(matcher, CapturePipeline(store), domain_audit_writer(audit, cloud=cloud))
    service.attach_capture(capture)
    app = shared_app()
    configure_ingest(app, service)
    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=BASE_URL)
    return Edge(
        app,
        client,
        service,
        publisher,
        producer,
        secret,
        capture,
        store,
        audit,
        wrapper,
        cloud,
        domain_of(cloud),
    )


# --- traffic --------------------------------------------------------------------------------------


def telemetry_data(event_id: str, *, cloud: str, domain: str, **extra: Any) -> dict[str, Any]:
    return {
        "schema_version": "1.0.0",
        "event_id": event_id,
        "event_time": EVENT_TIME,
        "cloud": cloud,
        "customer_id": CUSTOMER,
        "source_id": SOURCE,
        "domain_id": domain,
        **extra,
    }


def cloudevent(data: Mapping[str, Any], ce_id: str | None = None) -> dict[str, Any]:
    return {
        "specversion": "1.0",
        "id": ce_id or "ce-" + secrets.token_hex(6),
        "source": "synthetic/capture-sources",
        "type": TELEMETRY_TYPE,
        "datacontenttype": "application/json",
        "data": dict(data),
    }


def gateway_trace_id(correlation_id: str) -> str:
    """How the poller derives an envelope trace id from a non-GUID correlation id."""
    return hashlib.sha256(correlation_id.encode("utf-8")).hexdigest()[:32]


def gateway_pair(
    edge: Edge, texts: Mapping[str, str], *, event_id: str | None = None, domain: str | None = None
) -> dict[str, Any]:
    """One ``{event, content}`` pair as the gateway poller posts it: the event id is the gateway
    correlation id, the event carries no trace id, the envelope's is derived from that id."""
    correlation = event_id or "gw-" + secrets.token_hex(10)
    data = telemetry_data(
        correlation,
        cloud=edge.cloud,
        domain=domain or edge.domain,
        request_id=correlation,
        span_kind="model_call",  # as the gateway mapping of the Azure Monitor connector
        provider="azure_openai",
        model="gpt-synthetic",
        outcome="success",
    )
    content = {
        "schema_version": "1.2.0",
        "cloud": edge.cloud,
        "source_id": SOURCE,
        "event_id": correlation,
        "trace_id": gateway_trace_id(correlation),
        "occurred_at": EVENT_TIME,
        "parts": [{"part": k, "text": v, "truncated": False} for k, v in texts.items()],
    }
    return {"event": cloudevent(data), "content": content}


def sdk_shaped_pair(
    edge: Edge,
    texts: Mapping[str, str],
    *,
    event_id: str | None = None,
    domain: str | None = None,
    **content_extra: Any,
) -> dict[str, Any]:
    """What the SDK would post, built by hand (a client that posts without asking first)."""
    trace = trace_hex()
    interaction = (event_id or f"{trace}:{span_hex()}") + ":interaction"
    data = telemetry_data(
        interaction, cloud=edge.cloud, domain=domain or edge.domain, trace_id=trace
    )
    content = {
        "schema_version": "1.2.0",
        "event_id": interaction,
        "trace_id": trace,
        "occurred_at": EVENT_TIME,
        "parts": [{"part": k, "text": v, "truncated": False} for k, v in texts.items()],
        **content_extra,
    }
    return {"event": cloudevent(data), "content": content}


def attr(key: str, value: Any) -> dict[str, Any]:
    return {"key": key, "value": {"stringValue": value}}


def tool_span(arguments: str | None, result: str | None, **extra: str) -> dict[str, Any]:
    attrs: dict[str, str] = {"gen_ai.operation.name": "execute_tool", **extra}
    if arguments is not None:
        attrs[TOOL_ARGUMENTS] = arguments
    if result is not None:
        attrs[TOOL_RESULT] = result
    return {
        "traceId": trace_hex(),
        "spanId": span_hex(),
        # A tool call is a child span (the contract requires its parent for ``tool_call``).
        "parentSpanId": span_hex(),
        "name": "execute_tool synthetic",
        "status": {"code": 1},
        "startTimeUnixNano": "1765799940000000000",
        "endTimeUnixNano": "1765799940250000000",
        "attributes": [attr(k, v) for k, v in attrs.items()],
    }


def traces_doc(spans: list[dict[str, Any]], *, domain: str | None) -> dict[str, Any]:
    resource = [attr("neurosphere.source_id", SOURCE)]
    if domain is not None:
        resource.append(attr("neurosphere.domain_id", domain))
    return {
        "resourceSpans": [
            {
                "resource": {"attributes": resource},
                "scopeSpans": [{"scope": {"name": "synthetic"}, "spans": spans}],
            }
        ]
    }


# --- the SDK against the in-process edge ----------------------------------------------------------


@contextmanager
def sdk_session(
    edge: Edge,
    monkeypatch: pytest.MonkeyPatch,
    *,
    domain: str | None = None,
    parts: Iterable[str] | None = None,
) -> Iterator[RecordingTransport]:
    """``neurosphere_agent`` initialised against the edge app, capture opted in for ``domain``."""
    for name in ("NS_AGENT_CAPTURE_ENABLED", "NS_AGENT_CAPTURE_DOMAIN_ID"):
        monkeypatch.delenv(name, raising=False)

    async def no_sleep(_seconds: float) -> None:
        return None

    monkeypatch.setattr(agent_client, "_sleep", no_sleep)
    ns_agent.shutdown()
    agent_counters.reset()
    options: dict[str, Any] = {"enabled": True, "domain_id": domain or edge.domain}
    if parts is not None:
        options["parts"] = tuple(parts)
    configure(CaptureOptions(**options))
    transport = RecordingTransport(httpx.ASGITransport(app=edge.app))
    edge.wire = transport
    edge.bind()
    ns_agent.init(
        agent_id="agent-sources",
        ingest_url=BASE_URL,
        token=edge.token,
        transport=transport,
        max_attempts=1,
    )
    try:
        yield transport
    finally:
        configure(None)
        ns_agent.shutdown()


async def sdk_capture(event_id: str, **texts: str) -> CaptureOutcome:
    """``capture_interaction`` blocks on the SDK's own loop thread, so it runs off this loop."""
    return await asyncio.to_thread(capture_interaction, event_id, **texts)


def sdk_counters() -> dict[str, int]:
    return agent_counters.capture_counters()


def assert_accepted(response: httpx.Response) -> None:
    """202 with the one telemetry item accepted (content problems never cost the event)."""
    assert response.status_code == 202, response.status_code
    accepted = response.json()["accepted"]
    assert accepted == 1, response.json().get("rejected")


# --- one scenario per source ----------------------------------------------------------------------


@dataclass
class Scenario:
    source: str
    capture_on: bool
    issued: Issued = field(repr=False)
    credential: str = field(repr=False)
    edge: Edge = field(repr=False)
    captured: int
    failed: int
    #: Hub messages the traffic publishes: the SDK sends nothing when the scope says no.
    messages: int
    outcomes: list[CaptureOutcome] = field(default_factory=list[CaptureOutcome])

    @property
    def probes(self) -> list[str]:
        return self.issued.probes()


def _texts(issued: Issued, credential: str) -> dict[str, str]:
    return {
        "prompt": f"{issued.canary()} please use {credential} for the call",
        "response": f"done {issued.canary()}",
        "tool_input": json.dumps({"query": issued.canary(), "auth": credential}),
        "tool_output": json.dumps({"rows": [issued.canary()]}),
    }


async def _sdk_traffic(s: Scenario, monkeypatch: pytest.MonkeyPatch) -> None:
    edge, issued, credential = s.edge, s.issued, s.credential
    with sdk_session(edge, monkeypatch):
        s.outcomes.append(
            await sdk_capture(f"{trace_hex()}:{span_hex()}", **_texts(issued, credential))
        )
        edge.wrapper.fail = True
        s.outcomes.append(
            await sdk_capture(f"{trace_hex()}:{span_hex()}", **_texts(issued, credential))
        )
        edge.wrapper.fail = False
    # A client that posts content without asking (or after its scope answer went stale).
    response = await edge.post("/interactions", sdk_shaped_pair(edge, _texts(issued, credential)))
    assert_accepted(response)


async def _otlp_traffic(s: Scenario) -> None:
    edge, issued, credential = s.edge, s.issued, s.credential
    for fail in (False, True):
        texts = _texts(issued, credential)
        span = tool_span(texts["tool_input"], texts["tool_output"])
        edge.wrapper.fail = fail
        response = await edge.post("/otlp/traces", traces_doc([span], domain=edge.domain))
        edge.wrapper.fail = False
        assert_accepted(response)


async def _gateway_traffic(s: Scenario) -> None:
    edge, issued, credential = s.edge, s.issued, s.credential
    for fail in (False, True):
        texts = _texts(issued, credential)
        pair = gateway_pair(edge, {"prompt": texts["prompt"], "response": texts["response"]})
        edge.wrapper.fail = fail
        response = await edge.post("/interactions", pair)
        edge.wrapper.fail = False
        assert_accepted(response)


async def run_scenario(
    source: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, capture_on: bool
) -> Scenario:
    """Per source: one interaction captured, one whose key wrap fails (an index-only drop) and,
    for the SDK, one pushed by a client that never asked. OFF stores nothing."""
    edge = await make_edge(tmp_path, monkeypatch, kind=SOURCE_KIND[source], capture_on=capture_on)
    issued = Issued()
    credential = issued.credential()
    expected_captured = 2 if source == "sdk" else 1
    s = Scenario(
        source,
        capture_on,
        issued,
        credential,
        edge,
        captured=expected_captured if capture_on else 0,
        failed=1 if capture_on else 0,
        messages=(3 if capture_on else 1) if source == "sdk" else 2,
    )
    if source == "sdk":
        await _sdk_traffic(s, monkeypatch)
    elif source == "otlp_tool":
        await _otlp_traffic(s)
    else:
        await _gateway_traffic(s)
    return s


def published_states(edge: Edge) -> list[str | None]:
    """``payload_ref.redaction_state`` of every published message (``None``: no reference)."""
    out: list[str | None] = []
    for message in edge.messages:
        ref = message.data.get("payload_ref")
        out.append(ref["redaction_state"] if isinstance(ref, dict) else None)
    return out


# --- worker ---------------------------------------------------------------------------------------

T0: Final = datetime(2026, 12, 15, 12, 30, tzinfo=UTC)


@dataclass
class WorkerSinks:
    quarantine: FakeQuarantineSink = field(default_factory=FakeQuarantineSink)
    archive: FakeArchiveSink = field(default_factory=FakeArchiveSink)
    ledger: FakeLedgerSink = field(default_factory=FakeLedgerSink)
    markers: FakeMarkerStore = field(default_factory=FakeMarkerStore)
    watermarks: FakeWatermarkStore = field(default_factory=FakeWatermarkStore)

    def deps(self, cloud: str) -> PipelineDeps:
        async def no_sleep(_seconds: float) -> None:
            return None

        return PipelineDeps(
            quarantine=self.quarantine,
            archive=self.archive,
            ledger=self.ledger,
            markers=self.markers,
            watermarks=self.watermarks,
            cloud=cloud,
            sleep=no_sleep,
            rng=lambda: 0.5,
            clock=lambda: T0,
        )


def raw_message(body: bytes, offset: int) -> RawMessage:
    return RawMessage(
        body=body,
        partition_id="0",
        offset=str(offset),
        sequence_number=offset,
        enqueued_time=T0 + timedelta(seconds=offset),
    )


async def run_worker(
    bodies: list[bytes], cloud: str = "commercial"
) -> tuple[BatchResult, WorkerSinks]:
    sinks = WorkerSinks()
    raws = [raw_message(body, offset) for offset, body in enumerate(bodies)]
    result = await process_batch(raws, sinks.deps(cloud), IngestionSettings())
    return result, sinks


def with_body(message_bytes: bytes, issued: Issued, credential: str) -> bytes:
    """A published message with a body put back in (what a broken producer would send)."""
    doc = json.loads(message_bytes)
    doc["data"]["prompt"] = f"{issued.canary()} smuggled {credential}"
    doc["data"]["gen_ai.output.messages"] = [{"role": "assistant", "content": issued.canary()}]
    return json.dumps(doc).encode()


# --- quarantine blob container --------------------------------------------------------------------


@dataclass
class _Item:
    name: str
    metadata: Mapping[str, str] | None


class _Download:
    def __init__(self, data: bytes) -> None:
        self._data = data

    async def readall(self) -> bytes:
        return self._data


class FakeBlobContainer:
    """In-memory ``BlobContainer`` (first write wins, like the real one with overwrite=False)."""

    def __init__(self) -> None:
        self.blobs: dict[str, bytes] = {}
        self.metadata: dict[str, dict[str, str]] = {}

    async def upload_blob(
        self,
        name: str,
        data: bytes,
        *,
        overwrite: bool = False,
        metadata: Mapping[str, str] | None = None,
    ) -> Any:
        if name in self.blobs and not overwrite:
            raise ResourceExistsError("exists")
        self.blobs[name] = bytes(data)
        self.metadata[name] = dict(metadata or {})
        return None

    async def download_blob(self, blob: str) -> _Download:
        if blob not in self.blobs:
            raise ResourceNotFoundError("missing")
        return _Download(self.blobs[blob])

    async def list_blobs(
        self, name_starts_with: str | None = None, include: list[str] | None = None
    ) -> AsyncIterator[_Item]:
        del include
        for name in sorted(self.blobs):
            if name_starts_with is None or name.startswith(name_starts_with):
                yield _Item(name, self.metadata.get(name))


# --- logs -----------------------------------------------------------------------------------------


@contextmanager
def recording_all_logs(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[logging.LogRecord]]:
    """Every record any logger handles (any thread, any level, before filters or handlers)."""
    seen: list[logging.LogRecord] = []
    original_handle = logging.Logger.handle

    def recording_handle(self: logging.Logger, record: logging.LogRecord) -> None:
        seen.append(record)
        original_handle(self, record)

    def always_enabled(self: logging.Logger, level: int) -> bool:
        del self, level
        return True

    with monkeypatch.context() as patch:
        patch.setattr(logging.Logger, "handle", recording_handle)
        patch.setattr(logging.Logger, "isEnabledFor", always_enabled)
        yield seen


def record_text(record: logging.LogRecord) -> str:
    parts = [record.getMessage(), repr(record.msg), repr(record.args)]
    if record.exc_info:
        parts.append("".join(traceback.format_exception(*record.exc_info)))
    if record.exc_text:
        parts.append(record.exc_text)
    if record.stack_info:
        parts.append(record.stack_info)
    parts.append(repr(record.__dict__))
    return "\n".join(parts)
