"""PRP-79 item 1: verify_connection reason codes, next steps and secrecy."""

from __future__ import annotations

import json
import uuid
from typing import Any

import httpx
import neurosphere_agent as ns
import pytest

BASE = "https://edge.example.test"
TOKEN = "ns-" + uuid.uuid4().hex
BODY_MARKER = "body-" + uuid.uuid4().hex


@pytest.fixture(autouse=True)
def _reset() -> Any:
    ns.shutdown()
    yield
    ns.shutdown()


def _init(handler: Any) -> None:
    ns.init(agent_id="a", ingest_url=BASE, token=TOKEN, transport=httpx.MockTransport(handler))


def _respond(status: int, **payload: Any) -> Any:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json={"detail": BODY_MARKER, **payload})

    return handler


def test_ok_probe_is_an_empty_valid_otlp_traces_post() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(202, json={"accepted": 0})

    _init(handler)
    check = ns.verify_connection()
    assert check.ok
    assert check.reason == "ok"
    assert check.status == 202
    assert seen[0].url.path == "/api/v1/ingest/otlp/traces"
    assert json.loads(seen[0].content) == {"resourceSpans": []}


@pytest.mark.parametrize(
    ("status", "payload", "reason"),
    [
        (503, {"reason": "ingest_not_configured"}, "ingest_not_configured"),
        (401, {}, "unauthorized"),
        (429, {}, "rate_limited"),
        (415, {}, "unsupported_media_type"),
        (400, {"reason": "unsupported_media_type"}, "unsupported_media_type"),
        (503, {}, "server_error"),
    ],
)
def test_failure_classes_carry_reason_and_next_step(
    status: int, payload: dict[str, Any], reason: str
) -> None:
    _init(_respond(status, **payload))
    check = ns.verify_connection()
    assert not check.ok
    assert check.reason == reason
    assert check.status == status
    assert len(check.next_step) > 20
    assert check.next_step.endswith(".")


def test_unreachable_on_connect_error_and_timeout() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    _init(refuse)
    check = ns.verify_connection()
    assert (check.ok, check.reason, check.status) == (False, "unreachable", None)
    ns.shutdown()

    def slow(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    _init(slow)
    assert ns.verify_connection().reason == "unreachable"


def test_probe_makes_a_single_attempt() -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(503, json={"reason": "ingest_not_configured"})

    _init(handler)
    ns.verify_connection()
    assert calls["n"] == 1


@pytest.mark.parametrize("status", [401, 429, 503, 415])
def test_result_never_contains_token_or_response_body(status: int) -> None:
    _init(_respond(status, echoed_token=TOKEN))
    check = ns.verify_connection()
    text = repr(check) + str(check) + json.dumps(check.__dict__, default=str)
    assert TOKEN not in text
    assert BODY_MARKER not in text
