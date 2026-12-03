"""PRP-79 item 1: prompt/response bodies never leave the process; drops are counted."""

from __future__ import annotations

import json
from typing import Any

import httpx
import neurosphere_agent as ns
import pytest

BASE = "https://edge.example.test"
TOKEN = "ns-tok-redaction"  # noqa: S105 - a fixture value, not a credential shape
PROMPT_TEXT = "tell me the launch codes"
REPLY_TEXT = "the launch codes are none"


@pytest.fixture(autouse=True)
def _reset() -> Any:
    ns.shutdown()
    yield
    ns.shutdown()


def _run(edge_requests: list[httpx.Request], **span_kwargs: Any) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        edge_requests.append(request)
        return httpx.Response(202, json={"accepted": 1})

    ns.init(agent_id="a", ingest_url=BASE, token=TOKEN, transport=httpx.MockTransport(handler))
    with ns.agent_span(**span_kwargs):
        pass


def _span_keys(request: httpx.Request) -> set[str]:
    span = json.loads(request.content)["resourceSpans"][0]["scopeSpans"][0]["spans"][0]
    return {item["key"] for item in span["attributes"]}


def test_prompt_and_response_attributes_are_dropped_and_counted() -> None:
    requests: list[httpx.Request] = []
    _run(
        requests,
        attributes={
            "gen_ai.input.messages": PROMPT_TEXT,
            "gen_ai.output.messages": REPLY_TEXT,
            "gen_ai.prompt": PROMPT_TEXT,
        },
    )
    assert ns.flush()
    counts = ns.dropped_fields()
    ns.shutdown()
    body = requests[0].content.decode()
    assert PROMPT_TEXT not in body
    assert REPLY_TEXT not in body
    keys = _span_keys(requests[0])
    assert not keys & {"gen_ai.input.messages", "gen_ai.output.messages", "gen_ai.prompt"}
    assert counts == {
        "gen_ai.input.messages": 1,
        "gen_ai.output.messages": 1,
        "gen_ai.prompt": 1,
    }


def test_ordinary_attribute_is_kept_and_body_attribute_dropped() -> None:
    requests: list[httpx.Request] = []
    _run(requests, attributes={"app.step": "plan", "app.response": REPLY_TEXT})
    ns.shutdown()
    keys = _span_keys(requests[0])
    assert "app.step" in keys
    assert "app.response" not in keys
    assert REPLY_TEXT not in requests[0].content.decode()


def test_cloudevent_data_bodies_are_dropped() -> None:
    requests: list[httpx.Request] = []
    _run(requests)
    check = ns.emit_event("com.example.step", {"step": 1, "prompt": PROMPT_TEXT})
    assert check.ok
    event_request = next(r for r in requests if r.url.path.endswith("/events"))
    assert PROMPT_TEXT not in event_request.content.decode()
    assert json.loads(event_request.content)["data"] == {"step": 1}


def test_there_is_no_option_to_send_bodies() -> None:
    import inspect

    for fn in (ns.init, ns.agent_span, ns.emit_event):
        names = set(inspect.signature(fn).parameters)
        assert not {n for n in names if "capture" in n or "prompt" in n or "content" in n}
