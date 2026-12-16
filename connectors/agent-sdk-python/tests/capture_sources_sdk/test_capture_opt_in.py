"""PRP-111 item 3: capture is off by default and needs the app, the server and the part to agree."""

from __future__ import annotations

import json
import threading
import uuid
from collections.abc import Callable
from typing import Any

import httpx
import neurosphere_agent as ns
import pytest
from neurosphere_agent import _client
from neurosphere_agent.capture import (
    ALL_PARTS,
    CaptureOptions,
    capture_counters,
    capture_interaction,
    configure,
)
from neurosphere_agent.capture import counters as counters_module
from neurosphere_agent.capture import scope as scope_module
from neurosphere_contracts.telemetry.v1.content_envelope import ContentEnvelope
from neurosphere_contracts.telemetry.v1.telemetry_event import TelemetryEvent

BASE = "https://edge.example.test"
DOMAIN = "commercial:synthco:sandbox:domain:dom-001"
TRACE = "0af7651916cd43dd8448eb211c80319c"
SPAN = "b7ad6b7169203331"
EVENT_ID = f"{TRACE}:{SPAN}"
SCOPE_PATH = "/api/v1/ingest/capture-scope"
CONTENT_PATH = "/api/v1/ingest/interactions"

Handler = Callable[[httpx.Request], httpx.Response]


def _scope(**changes: Any) -> dict[str, Any]:
    answer = {
        "allowed": True,
        "parts": list(ALL_PARTS),
        "max_part_chars": 8192,
        "capture_policy_version": 3,
        "cache_ttl_seconds": 60,
    }
    return {**answer, **changes}


class Edge:
    """Records every request; ``scope`` and ``content`` are the answers (or callables)."""

    def __init__(self, scope: Any = None, content: Any = None) -> None:
        self.requests: list[httpx.Request] = []
        self.scope = _scope() if scope is None else scope
        self.content = {"accepted": 1, "capture": "captured"} if content is None else content

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.path == SCOPE_PATH:
            return self._answer(self.scope, 200, request)
        return self._answer(self.content, 202, request)

    @staticmethod
    def _answer(answer: Any, status: int, request: httpx.Request) -> httpx.Response:
        if callable(answer):
            response = answer(request)
            assert isinstance(response, httpx.Response)
            return response
        return httpx.Response(status, json=answer)

    def paths(self) -> list[str]:
        return [r.url.path for r in self.requests]

    def posted(self) -> dict[str, Any]:
        bodies = [r.content for r in self.requests if r.url.path == CONTENT_PATH]
        assert len(bodies) == 1
        return json.loads(bodies[0])


def _start(edge: Handler, **kwargs: Any) -> None:
    ns.init(
        agent_id="agent-1",
        ingest_url=BASE,
        token="tok-" + uuid.uuid4().hex,
        transport=httpx.MockTransport(edge),
        **kwargs,
    )


def _opt_in(**kwargs: Any) -> None:
    configure(CaptureOptions(**{"enabled": True, "domain_id": DOMAIN, **kwargs}))


@pytest.fixture(autouse=True)
def _reset(monkeypatch: pytest.MonkeyPatch) -> Any:
    for name in ("NS_AGENT_CAPTURE_ENABLED", "NS_AGENT_CAPTURE_DOMAIN_ID"):
        monkeypatch.delenv(name, raising=False)

    async def no_sleep(seconds: float) -> None:
        return None

    monkeypatch.setattr(_client, "_sleep", no_sleep)
    ns.shutdown()
    configure(None)
    counters_module.reset()
    yield
    configure(None)
    ns.shutdown()


def _canary() -> str:
    return f"nscanary-{uuid.uuid4()}"


# --- opt in --------------------------------------------------------------------------------------


@pytest.mark.parametrize("value", [None, "", "false", "0", "1", "yes", "on", "truee", "enabled"])
def test_disabled_makes_no_request(monkeypatch: pytest.MonkeyPatch, value: str | None) -> None:
    if value is not None:
        monkeypatch.setenv("NS_AGENT_CAPTURE_ENABLED", value)
    monkeypatch.setenv("NS_AGENT_CAPTURE_DOMAIN_ID", DOMAIN)
    edge = Edge()
    _start(edge)
    outcome = capture_interaction(EVENT_ID, prompt=_canary())
    assert (outcome.captured, outcome.reason) == (False, "disabled")
    assert edge.requests == []
    assert set(capture_counters().values()) == {0}


def test_environment_opts_in_and_explicit_options_win(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NS_AGENT_CAPTURE_ENABLED", "True")
    monkeypatch.setenv("NS_AGENT_CAPTURE_DOMAIN_ID", DOMAIN)
    edge = Edge()
    _start(edge)
    outcome = capture_interaction(EVENT_ID, prompt="hello")
    assert outcome.captured
    assert json.loads(edge.requests[0].content) == {"domain_id": DOMAIN}
    seen = len(edge.requests)
    configure(CaptureOptions())  # explicit default: off
    outcome = capture_interaction(EVENT_ID, prompt="hello")
    assert outcome.reason == "disabled"
    assert len(edge.requests) == seen


def test_without_init_nothing_happens() -> None:
    _opt_in()
    outcome = capture_interaction(EVENT_ID, prompt="hello")
    assert outcome.reason == "sdk_not_configured"


def test_domain_is_required() -> None:
    edge = Edge()
    _start(edge)
    configure(CaptureOptions(enabled=True))
    outcome = capture_interaction(EVENT_ID, prompt="hello")
    assert outcome.reason == "domain_not_set"
    assert edge.requests == []
    assert capture_counters()["capture.failed"] == 1


def test_unknown_part_is_refused_at_configuration() -> None:
    with pytest.raises(ValueError, match="parts must be chosen from"):
        CaptureOptions(enabled=True, parts=("prompt", "thoughts"))


# --- server policy -------------------------------------------------------------------------------


def test_no_policy_sends_one_scope_request_and_no_content() -> None:
    text = _canary()
    edge = Edge(scope=_scope(allowed=False, parts=[]))
    _start(edge)
    _opt_in()
    first = capture_interaction(EVENT_ID, prompt=text, response=text)
    second = capture_interaction(EVENT_ID, prompt=text)
    assert first.reason == second.reason == "no_policy"
    assert edge.paths() == [SCOPE_PATH]
    assert text.encode() not in edge.requests[0].content
    assert capture_counters()["capture.skipped_no_policy"] == 2


def test_only_parts_both_sides_allow_are_on_the_wire() -> None:
    texts = {part: _canary() for part in ALL_PARTS}
    edge = Edge(scope=_scope(parts=["prompt", "response", "tool_input", "future_part"]))
    _start(edge)
    _opt_in()
    outcome = capture_interaction(EVENT_ID, **texts)
    assert outcome.captured
    assert outcome.parts == ("prompt", "response", "tool_input")
    sent = {p["part"]: p["text"] for p in edge.posted()["content"]["parts"]}
    assert sent == {name: texts[name] for name in ("prompt", "response", "tool_input")}
    wire = b"".join(r.content for r in edge.requests).decode()
    assert texts["tool_output"] not in wire
    assert texts["system_instructions"] not in wire


def test_options_narrow_the_policy_and_nothing_left_is_a_skip() -> None:
    edge = Edge()
    _start(edge)
    _opt_in(parts=("response",))
    outcome = capture_interaction(EVENT_ID, prompt=_canary(), response="  ")
    assert outcome.reason == "nothing_to_send"
    assert edge.paths() == [SCOPE_PATH]
    assert capture_counters()["capture.skipped_no_policy"] == 1


@pytest.mark.parametrize(
    "answer",
    [
        [],
        {},
        _scope(allowed="true"),
        _scope(allowed=1),
        _scope(parts="prompt"),
        _scope(parts=[1]),
        _scope(max_part_chars=0),
        _scope(max_part_chars=True),
        _scope(cache_ttl_seconds=None),
        _scope(cache_ttl_seconds=-1),
        lambda request: httpx.Response(200, content=b"<html>"),
    ],
)
def test_malformed_scope_answer_is_not_allowed(
    answer: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = {"t": 100.0}
    monkeypatch.setattr(scope_module, "_monotonic", lambda: now["t"])
    edge = Edge(scope=answer)
    _start(edge)
    _opt_in()
    outcome = capture_interaction(EVENT_ID, prompt=_canary())
    assert outcome.reason == "scope_malformed"
    assert CONTENT_PATH not in edge.paths()
    assert capture_counters()["capture.failed"] == 1
    # Not remembered as an answer: a good one is picked up after the short hold-off.
    edge.scope = _scope()
    now["t"] += scope_module.FAILURE_HOLD_OFF_SECONDS
    outcome = capture_interaction(EVENT_ID, prompt="hello")
    assert outcome.captured


@pytest.mark.parametrize(
    ("status", "reason"), [(401, "unauthorized"), (403, "unauthorized"), (500, "server_error")]
)
def test_failed_scope_request_sends_no_content(status: int, reason: str) -> None:
    edge = Edge(scope=lambda request: httpx.Response(status, json={}))
    _start(edge)
    _opt_in()
    outcome = capture_interaction(EVENT_ID, prompt=_canary())
    assert outcome.reason == reason
    outcome = capture_interaction(EVENT_ID, prompt=_canary())
    assert outcome.reason == reason  # hold-off
    assert edge.paths() == [SCOPE_PATH]


def test_scope_is_cached_for_its_lifetime_per_source_and_domain(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = {"t": 100.0}
    monkeypatch.setattr(scope_module, "_monotonic", lambda: now["t"])
    edge = Edge()
    _start(edge)
    _opt_in()
    for moment in (100.0, 159.9):
        now["t"] = moment
        outcome = capture_interaction(EVENT_ID, prompt="hello")
        assert outcome.captured
    assert edge.paths().count(SCOPE_PATH) == 1
    edge.scope = _scope(allowed=False, parts=[])  # policy switched off
    now["t"] = 160.0
    outcome = capture_interaction(EVENT_ID, prompt="hello")
    assert outcome.reason == "no_policy"
    _opt_in(source_id="src-2")
    capture_interaction(EVENT_ID, prompt="hello")
    questions = [json.loads(r.content) for r in edge.requests if r.url.path == SCOPE_PATH]
    assert questions[-1] == {"domain_id": DOMAIN, "source_id": "src-2"}
    assert len(questions) == 3


def test_concurrent_calls_share_one_scope_request() -> None:
    edge = Edge()
    _start(edge)
    _opt_in()
    results: list[bool] = []
    threads = [
        threading.Thread(
            target=lambda: results.append(capture_interaction(EVENT_ID, prompt="hello").captured)
        )
        for _ in range(8)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert results == [True] * 8
    assert edge.paths().count(SCOPE_PATH) == 1
    assert capture_counters()["capture.sent"] == 8


def test_a_new_init_does_not_reuse_the_old_scope_answer() -> None:
    _start(Edge())
    _opt_in()
    outcome = capture_interaction(EVENT_ID, prompt="hello")
    assert outcome.captured
    ns.shutdown()
    other = Edge(scope=_scope(allowed=False, parts=[]))
    _start(other)
    outcome = capture_interaction(EVENT_ID, prompt="hello")
    assert outcome.reason == "no_policy"
    assert other.paths() == [SCOPE_PATH]


# --- the post ------------------------------------------------------------------------------------


def test_event_and_envelope_fit_the_contracts() -> None:
    edge = Edge()
    _start(edge)
    _opt_in(source_id="src-1")
    outcome = capture_interaction(EVENT_ID, prompt="hello")
    assert outcome.captured
    document = edge.posted()
    assert set(document) == {"event", "content"}
    event = document["event"]
    assert event["type"] == "com.neurosphere.telemetry.v1"
    data = event["data"]
    assert data["event_id"] == event["id"] == f"{EVENT_ID}:interaction"
    assert (data["domain_id"], data["trace_id"]) == (DOMAIN, TRACE)
    assert data["span_kind"] == "unknown"
    assert "token_breakdown" not in data
    assert "span_id" not in data
    # The edge stamps the customer from the producer registration.
    TelemetryEvent.model_validate({**data, "customer_id": "synthco"})
    envelope = ContentEnvelope.model_validate(document["content"])
    assert envelope.event_id.root == data["event_id"]
    assert (envelope.trace_id.root, envelope.source_id.root) == (TRACE, "src-1")
    assert envelope.cloud == "commercial"


def test_unknown_source_and_cloud_are_left_out_not_guessed() -> None:
    edge = Edge()
    _start(edge)
    _opt_in(domain_id="dom-001")
    outcome = capture_interaction(EVENT_ID, prompt="hello")
    assert outcome.captured
    document = edge.posted()
    for part in (document["event"]["data"], document["content"]):
        assert not {"source_id", "cloud", "customer_id"} & set(part)


def test_trace_id_falls_back_to_the_current_span_then_a_new_one() -> None:
    edge = Edge()
    _start(edge)
    _opt_in()
    with ns.agent_span(model="m") as span:
        expected = format(span.get_span_context().trace_id, "032x")
        outcome = capture_interaction("evt-1", prompt="hello")
        assert outcome.captured
    outcome = capture_interaction("0" * 32 + ":" + "0" * 16, prompt="hello")
    assert outcome.captured
    ns.flush()
    bodies = [json.loads(r.content) for r in edge.requests if r.url.path == CONTENT_PATH]
    assert bodies[0]["content"]["trace_id"] == expected
    generated = bodies[1]["content"]["trace_id"]
    assert len(generated) == 32
    assert int(generated, 16) != 0
    assert bodies[1]["event"]["data"]["trace_id"] == generated


def test_long_event_ids_stay_inside_the_limit_and_distinct() -> None:
    edge = Edge()
    _start(edge)
    _opt_in()
    for tail in ("a", "b"):
        outcome = capture_interaction("e" * 400 + tail, prompt="hello")
        assert outcome.captured
    ids = [
        json.loads(r.content)["content"]["event_id"]
        for r in edge.requests
        if r.url.path == CONTENT_PATH
    ]
    assert all(len(i) == 256 and i.endswith(":interaction") for i in ids)
    assert ids[0] != ids[1]


def _timeout(request: httpx.Request) -> httpx.Response:
    raise httpx.ReadTimeout("slow", request=request)


@pytest.mark.parametrize(
    ("answer", "reason"),
    [
        (lambda request: httpx.Response(500, json={}), "server_error"),
        (lambda request: httpx.Response(503, json={}), "server_error"),
        (lambda request: httpx.Response(422, json={}), "rejected"),
        (_timeout, "unreachable"),
    ],
)
def test_content_is_posted_once_on_failure(answer: Any, reason: str) -> None:
    edge = Edge(content=answer)
    _start(edge, max_attempts=3)
    _opt_in()
    outcome = capture_interaction(EVENT_ID, prompt="hello")
    assert (outcome.captured, outcome.reason) == (False, reason)
    assert edge.paths().count(CONTENT_PATH) == 1
    assert capture_counters()["capture.failed"] == 1


def test_rate_limited_content_is_retried() -> None:
    answers = iter([429, 429, 202])

    def content(request: httpx.Request) -> httpx.Response:
        return httpx.Response(next(answers), json={"capture": "captured"})

    edge = Edge(content=content)
    _start(edge, max_attempts=3)
    _opt_in()
    outcome = capture_interaction(EVENT_ID, prompt="hello")
    assert outcome.captured
    assert edge.paths().count(CONTENT_PATH) == 3


@pytest.mark.parametrize(
    ("capture", "reason", "counter"),
    [
        ("skipped_no_policy", "no_policy", "capture.skipped_no_policy"),
        ("dropped", "edge_dropped", "capture.failed"),
        ("shed", "edge_shed", "capture.failed"),
        ("failed", "edge_failed", "capture.failed"),
        (None, "result_unknown", "capture.failed"),
        (["captured"], "result_unknown", "capture.failed"),
    ],
)
def test_accepted_but_not_captured_is_not_reported_as_sent(
    capture: Any, reason: str, counter: str
) -> None:
    edge = Edge(content={"accepted": 1, "capture": capture})
    _start(edge)
    _opt_in()
    outcome = capture_interaction(EVENT_ID, prompt="hello")
    assert (outcome.captured, outcome.reason, outcome.status) == (False, reason, 202)
    counts = capture_counters()
    assert counts[counter] == 1
    assert counts["capture.sent"] == 0


def test_an_interaction_the_edge_skips_keeps_the_cached_scope() -> None:
    # The edge gives the same answer for an interaction left out by sampling.
    edge = Edge(content={"accepted": 1, "capture": "skipped_no_policy"})
    _start(edge)
    _opt_in()
    capture_interaction(EVENT_ID, prompt="hello")
    capture_interaction(EVENT_ID, prompt="hello")
    assert edge.paths() == [SCOPE_PATH, CONTENT_PATH, CONTENT_PATH]


# --- spans and events keep dropping tool content (D8) --------------------------------------------


def test_tool_arguments_and_results_never_travel_in_spans_or_events() -> None:
    text = _canary()
    edge = Edge()
    _start(edge)
    with ns.agent_span(
        tool_name="lookup",
        attributes={
            "gen_ai.tool.call.arguments": text,
            "gen_ai.tool.call.result": text,
            "gen_ai.prompt": text,
            "app.step": "plan",
        },
    ):
        pass
    flushed = ns.flush()
    assert flushed
    assert ns.dropped_fields() == {
        "gen_ai.tool.call.arguments": 1,
        "gen_ai.tool.call.result": 1,
        "gen_ai.prompt": 1,
    }
    check = ns.emit_event(
        "com.example.step",
        {"step": 1, "calls": [{"GenAI": 1, "Gen_AI.Tool.Call.Result": {"deep": text}}]},
    )
    assert check.ok
    wire = b"".join(r.content for r in edge.requests).decode()
    assert text not in wire
    assert "app.step" in wire
    assert json.loads(edge.requests[-1].content)["data"] == {"step": 1, "calls": [{"GenAI": 1}]}
