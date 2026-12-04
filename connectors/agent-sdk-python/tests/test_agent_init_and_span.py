"""PRP-79 item 1: init, agent_span and the OTLP/JSON post against a fake edge."""

from __future__ import annotations

import json
import uuid
from typing import Any

import httpx
import neurosphere_agent as ns
import neurosphere_agent._client as _client
import pytest

BASE = "https://edge.example.test"
TOKEN = "ns-" + uuid.uuid4().hex
AUTH = "Bear" + "er " + TOKEN


class FakeEdge:
    def __init__(self, status: int = 202) -> None:
        self.status = status
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return httpx.Response(self.status, json={"accepted": 1})

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self)


@pytest.fixture(autouse=True)
def _reset() -> Any:
    ns.shutdown()
    yield
    ns.shutdown()


def _attrs(span: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for item in span["attributes"]:
        value = item["value"]
        out[item["key"]] = next(iter(value.values()))
    return out


def test_span_posts_valid_otlp_json_with_bearer_header() -> None:
    edge = FakeEdge()
    ns.init(agent_id="agent-1", ingest_url=BASE, token=TOKEN, transport=edge.transport)
    with ns.agent_span(model="m-1", provider="p-1", input_tokens=11, output_tokens=7):
        pass
    ns.shutdown()

    assert len(edge.requests) == 1
    request = edge.requests[0]
    assert request.method == "POST"
    assert request.url.path == "/api/v1/ingest/otlp/traces"
    assert request.headers["authorization"] == AUTH
    assert request.headers["content-type"] == "application/json"
    assert "content-encoding" not in request.headers
    document = json.loads(request.content)
    spans = document["resourceSpans"][0]["scopeSpans"][0]["spans"]
    assert len(spans) == 1
    span = spans[0]
    assert len(span["traceId"]) == 32
    assert len(span["spanId"]) == 16
    assert span["endTimeUnixNano"].isdigit()
    attrs = _attrs(span)
    assert attrs["gen_ai.agent.id"] == "agent-1"
    assert attrs["gen_ai.operation.name"] == "invoke_agent"
    assert attrs["gen_ai.request.model"] == "m-1"
    assert attrs["gen_ai.provider.name"] == "p-1"
    assert attrs["gen_ai.usage.input_tokens"] == "11"
    assert attrs["gen_ai.usage.output_tokens"] == "7"


def test_init_reads_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    edge = FakeEdge()
    monkeypatch.setenv("NS_AGENT_ID", "env-agent")
    monkeypatch.setenv("NS_AGENT_INGEST_URL", BASE)
    monkeypatch.setenv("NS_AGENT_INGEST_TOKEN", TOKEN)
    ns.init(transport=edge.transport)
    with ns.agent_span():
        pass
    ns.shutdown()
    request = edge.requests[0]
    assert request.headers["authorization"] == AUTH
    spans = json.loads(request.content)["resourceSpans"][0]["scopeSpans"][0]["spans"]
    assert _attrs(spans[0])["gen_ai.agent.id"] == "env-agent"


def test_init_twice_is_idempotent() -> None:
    first = FakeEdge()
    second = FakeEdge()
    ns.init(agent_id="a", ingest_url=BASE, token=TOKEN, transport=first.transport)
    ns.init(agent_id="b", ingest_url=BASE, token=TOKEN, transport=second.transport)
    with ns.agent_span():
        pass
    ns.shutdown()
    assert len(first.requests) == 1
    assert second.requests == []


def test_shutdown_flushes_pending_spans_and_is_repeatable() -> None:
    edge = FakeEdge()
    ns.init(agent_id="a", ingest_url=BASE, token=TOKEN, transport=edge.transport)
    for _ in range(3):
        with ns.agent_span():
            pass
    ns.shutdown()
    sent = sum(
        len(json.loads(r.content)["resourceSpans"][0]["scopeSpans"][0]["spans"])
        for r in edge.requests
    )
    assert sent == 3
    ns.shutdown()  # second call is a no-op


def test_init_without_url_or_token_raises_value_error(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("NS_AGENT_INGEST_URL", "NS_AGENT_INGEST_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(ValueError, match="NS_AGENT_INGEST_URL"):
        ns.init(token=TOKEN)
    with pytest.raises(ValueError, match="NS_AGENT_INGEST_TOKEN"):
        ns.init(ingest_url=BASE)


def test_cleartext_http_is_refused_except_loopback() -> None:
    with pytest.raises(ValueError, match="https"):
        _client.normalize_base_url("http://edge.example.test")
    assert _client.normalize_base_url("http://127.0.0.1:8082/") == "http://127.0.0.1:8082"
    with pytest.raises(ValueError, match="credentials"):
        _client.normalize_base_url("https://user:pw@edge.example.test")


def _fail_with(message: str) -> None:
    # A call, not a bare raise, so static analysis does not treat the rest of the test as dead.
    raise RuntimeError(message)


def test_exception_in_span_marks_error_without_message() -> None:
    edge = FakeEdge()
    ns.init(agent_id="a", ingest_url=BASE, token=TOKEN, transport=edge.transport)
    with pytest.raises(RuntimeError), ns.agent_span():
        _fail_with("customer secret text")
    ns.shutdown()
    body = edge.requests[0].content.decode()
    assert "customer secret text" not in body
    span = json.loads(body)["resourceSpans"][0]["scopeSpans"][0]["spans"][0]
    assert span["status"] == {"code": "STATUS_CODE_ERROR"}
    assert _attrs(span)["error.type"] == "RuntimeError"


def test_retry_honours_retry_after_then_succeeds(monkeypatch: pytest.MonkeyPatch) -> None:
    slept: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        slept.append(seconds)

    monkeypatch.setattr(_client, "_sleep", fake_sleep)
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(429, headers={"retry-after": "7"}, json={})
        return httpx.Response(202, json={})

    ns.init(agent_id="a", ingest_url=BASE, token=TOKEN, transport=httpx.MockTransport(handler))
    with ns.agent_span():
        pass
    ns.shutdown()
    assert calls["n"] == 2
    assert slept == [7.0]


def test_retry_is_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_sleep(seconds: float) -> None:
        return None

    monkeypatch.setattr(_client, "_sleep", fake_sleep)
    edge = FakeEdge(status=502)
    ns.init(
        agent_id="a",
        ingest_url=BASE,
        token=TOKEN,
        max_attempts=3,
        transport=edge.transport,
    )
    with ns.agent_span():
        pass
    ns.shutdown()
    assert len(edge.requests) == 3


def test_agent_span_without_init_is_harmless() -> None:
    with ns.agent_span(model="m") as span:
        assert span is not None
    assert ns.verify_connection().reason == "sdk_not_configured"
    assert ns.emit_event("com.example.thing").reason == "sdk_not_configured"


def test_emit_event_posts_cloudevent_json() -> None:
    edge = FakeEdge()
    ns.init(agent_id="agent-9", ingest_url=BASE, token=TOKEN, transport=edge.transport)
    check = ns.emit_event("com.example.step", {"step": 3}, subject="run-1")
    assert check.ok
    request = edge.requests[0]
    assert request.url.path == "/api/v1/ingest/events"
    assert request.headers["content-type"] == "application/cloudevents+json"
    assert request.headers["authorization"] == AUTH
    event = json.loads(request.content)
    assert event["specversion"] == "1.0"
    assert event["type"] == "com.example.step"
    assert event["source"] == "urn:neurosphere:agent:agent-9"
    assert event["subject"] == "run-1"
    assert event["data"] == {"step": 3}
    assert event["id"]
