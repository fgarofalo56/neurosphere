"""PRP-111 item 2b: what the independent review of the ingest edge found.

Government gateway content, a ``payload_ref`` sent by a producer, the item cap against tool-only
spans, the span id of pushed content, and content that leaves nothing once cut.
"""

from __future__ import annotations

import logging
import secrets
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from interaction_capture_edge import edge_helpers as h  # pyright: ignore[reportMissingImports]
from neurosphere_api.admin.capture.models import GOVERNMENT_UNVERIFIED
from neurosphere_api.ingest.content_mapping import TOOL_INPUT_ATTRIBUTES, TOOL_OUTPUT_ATTRIBUTES
from neurosphere_core.interactions.capture import TRUNCATION_GUARD_CHARS

from .content_route_helpers import Edge, assert_no_issued, envelope, event, make_edge, push

PUSH = "/interactions"
(ARGUMENTS,) = TOOL_INPUT_ATTRIBUTES
(RESULT,) = TOOL_OUTPUT_ATTRIBUTES
SPAN_IDS = [f"b7ad6b716920333{i}" for i in range(1, 8)]
GOV_DOMAIN = f"government:{h.CUSTOMER}:neurosphere:domain:support"
NOT_ALLOWED = {
    "allowed": False,
    "parts": [],
    "max_part_chars": 0,
    "capture_policy_version": None,
    "cache_ttl_seconds": 60,
}


@pytest.fixture(autouse=True)
def no_generated_value_in_logs(caplog: pytest.LogCaptureFixture) -> Iterator[None]:
    h.ISSUED.clear()
    caplog.set_level(logging.DEBUG)
    yield
    assert_no_issued("\n".join([caplog.text, *(repr(r.__dict__) for r in caplog.records)]))


def mark() -> str:
    value = "nscanary" + secrets.token_hex(8)
    h.ISSUED.append(value)
    return value


# --- 1. a gateway source in Government is not supported -----------------------------------------


async def _government_edge(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str) -> Edge:
    return await make_edge(
        tmp_path,
        monkeypatch,
        registration={"cloud": "government", "sources": {h.SOURCE: kind}},
        edge_cloud="government",
        policies=[h.policy_doc(cloud="government", domain_id=GOV_DOMAIN)],
    )


async def _send_government(edge: Edge, route: str) -> Any:
    claims = {"cloud": "government", "domain_id": GOV_DOMAIN}
    if route == PUSH:
        body = {"event": event(**claims), "content": envelope({"prompt": mark()})}
        return await edge.post(route, body)
    if route == "/events":
        return await edge.post(route, event(**claims, prompt=mark()), content_type=h.STRUCTURED)
    spans = [h.span(SPAN_IDS[0], {"gen_ai.prompt": mark()})]
    return await edge.post(route, h.traces_doc(spans, domain=GOV_DOMAIN))


@pytest.mark.parametrize("route", [PUSH, "/events", "/otlp/traces"])
async def test_a_government_gateway_source_is_never_captured(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, route: str
) -> None:
    edge = await _government_edge(tmp_path, monkeypatch, "gateway")

    response = await _send_government(edge, route)

    assert response.status_code == 202, response.text
    assert response.json()["accepted"] == 1
    if route == PUSH:
        assert response.json()["capture"] == "dropped"
    assert GOVERNMENT_UNVERIFIED not in response.text
    edge.assert_nothing_stored()
    edge.assert_published_clean()
    (message,) = edge.publisher.messages
    assert message.data["payload_ref"] is None
    # The same reason code as the status row of the gateway source.
    assert edge.snapshot()["dropped_reasons"] == {GOVERNMENT_UNVERIFIED: 1}
    assert edge.audit.drafts == []


@pytest.mark.parametrize("route", [PUSH, "/events", "/otlp/traces"])
async def test_other_government_sources_are_captured(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, route: str
) -> None:
    edge = await _government_edge(tmp_path, monkeypatch, "application")
    response = await _send_government(edge, route)
    assert response.status_code == 202, response.text
    assert [d["redaction_state"] for d in edge.documents] == ["not_required"]
    assert edge.snapshot()["captured"] == 1
    assert edge.snapshot()["dropped_reasons"] == {}


@pytest.mark.parametrize("kind", ["gateway", "application"])
async def test_capture_scope_refuses_only_the_government_gateway_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    edge = await _government_edge(tmp_path, monkeypatch, kind)
    answer = (await edge.post("/capture-scope", {"domain_id": GOV_DOMAIN})).json()
    if kind == "gateway":
        assert answer == NOT_ALLOWED
    else:
        assert answer["allowed"] is True


async def test_capture_scope_allows_a_commercial_gateway_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    edge = await make_edge(tmp_path, monkeypatch, registration={"sources": {h.SOURCE: "gateway"}})
    answer = (await edge.post("/capture-scope", {"domain_id": h.DOMAIN})).json()
    assert answer["allowed"] is True


# --- 2. only the pipeline sets payload_ref ------------------------------------------------------


def _forged() -> dict[str, Any]:
    return {"pointer": "interaction:" + mark(), "redaction_state": "redacted"}


async def _send_event(edge: Edge, route: str, item: dict[str, Any], content: Any) -> Any:
    if route == PUSH:
        return await edge.post(route, {"event": item, "content": content})
    return await edge.post(route, item, content_type=h.STRUCTURED)


@pytest.mark.parametrize("attach", [True, False])
@pytest.mark.parametrize("route", [PUSH, "/events"])
async def test_a_producer_cannot_set_payload_ref(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, route: str, attach: bool
) -> None:
    edge = await make_edge(tmp_path, monkeypatch, attach=attach)

    response = await _send_event(edge, route, event(payload_ref=_forged()), None)

    assert response.status_code == 202, response.text
    assert response.json()["accepted"] == 1
    assert response.json()["dropped_fields"] == {"payload_ref": 1}
    (message,) = edge.publisher.messages
    assert message.data["payload_ref"] is None
    assert message.data["trace_id"] == h.TRACE  # the rest of the event is kept
    edge.assert_published_clean()


async def test_payload_refs_are_counted_per_batch_whatever_their_shape(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A malformed one no longer costs the event; a null one claims nothing and is not counted."""
    edge = await make_edge(tmp_path, monkeypatch)
    refs: list[Any] = [_forged(), mark(), [], None]
    items = [event(f"evt-{i}", payload_ref=ref) for i, ref in enumerate(refs)]
    items.append(event("evt-plain"))

    response = await edge.post("/events", items, content_type=h.BATCH)

    assert response.json()["accepted"] == 5
    assert response.json()["dropped_fields"] == {"payload_ref": 3}
    assert [m.data["payload_ref"] for m in edge.publisher.messages] == [None] * 5
    edge.assert_published_clean()


@pytest.mark.parametrize("route", [PUSH, "/events"])
async def test_a_real_capture_replaces_a_forged_payload_ref(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, route: str
) -> None:
    edge = await make_edge(tmp_path, monkeypatch)
    extra = {} if route == PUSH else {"prompt": mark()}
    item = event(payload_ref=_forged(), **extra)

    response = await _send_event(edge, route, item, envelope({"prompt": mark()}))

    assert response.json()["dropped_fields"].get("payload_ref") == 1
    (document,) = edge.documents
    (message,) = edge.publisher.messages
    assert message.data["payload_ref"]["interaction_id"] == document["interaction_id"]
    edge.assert_published_clean()


async def test_a_span_cannot_set_payload_ref(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    edge = await make_edge(tmp_path, monkeypatch)
    span = h.span(SPAN_IDS[0], {"payload_ref": mark()}) | {"payload_ref": _forged()}
    response = await edge.post("/otlp/traces", h.traces_doc([span], domain=h.DOMAIN))
    assert response.json()["accepted"] == 1
    (message,) = edge.publisher.messages
    assert message.data["payload_ref"] is None
    edge.assert_published_clean()


# --- 3. the item cap ----------------------------------------------------------------------------


def _tool_only(i: int) -> dict[str, Any]:
    """An argument named like a body field does not make the span a body item."""
    span = h.span(SPAN_IDS[i], {RESULT: mark()})
    argument = {"kvlistValue": {"values": [h.attr("prompt", mark())]}}
    span["attributes"].append({"key": ARGUMENTS, "value": argument})
    return span


def _prompt(i: int, **attrs: str) -> dict[str, Any]:
    return h.span(SPAN_IDS[i], {"gen_ai.prompt": mark(), **attrs})


async def _captured_spans(edge: Edge, spans: list[dict[str, Any]]) -> set[str]:
    response = await edge.post("/otlp/traces", h.traces_doc(spans, domain=h.DOMAIN))
    assert response.json()["accepted"] == len(spans), response.text
    edge.assert_published_clean()
    return {document["span_id"] for document in edge.documents}


async def test_tool_only_spans_do_not_crowd_out_a_later_prompt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    edge = await make_edge(tmp_path, monkeypatch, max_items_per_request=2)  # no tool parts
    captured = await _captured_spans(edge, [_tool_only(0), _tool_only(1), _prompt(2)])
    assert captured == {SPAN_IDS[2]}
    assert edge.snapshot()["capture_skipped_item_cap"] == 1


async def test_body_items_first_then_tool_only_items_then_the_cap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    policy = h.policy_doc(parts=["prompt", "tool_input", "tool_output"])
    edge = await make_edge(tmp_path, monkeypatch, policies=[policy], max_items_per_request=3)
    spans = [
        h.span(SPAN_IDS[0], {"gen_ai.prompt": "  ", RESULT: mark()}),  # blank body: tool-only
        _tool_only(1),
        _prompt(2, **{RESULT: mark()}),
        h.span(SPAN_IDS[3], {}),
        _tool_only(4),
        _prompt(5),
    ]
    captured = await _captured_spans(edge, spans)
    assert captured == {SPAN_IDS[0], SPAN_IDS[2], SPAN_IDS[5]}
    assert edge.snapshot()["capture_skipped_item_cap"] == 2


async def test_body_items_over_the_cap_are_counted_with_the_tool_only_ones(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    edge = await make_edge(tmp_path, monkeypatch, max_items_per_request=1)
    spans = [_tool_only(0), _prompt(1), _prompt(2), _prompt(3, **{RESULT: mark()})]
    assert await _captured_spans(edge, spans) == {SPAN_IDS[1]}
    assert edge.snapshot()["capture_skipped_item_cap"] == 3


# --- 4. the span id of pushed content -----------------------------------------------------------


@pytest.mark.parametrize(
    ("on_event", "on_envelope", "expected"),
    [
        (None, SPAN_IDS[0], SPAN_IDS[0]),
        (SPAN_IDS[1], SPAN_IDS[0], SPAN_IDS[1]),
        (SPAN_IDS[1], None, SPAN_IDS[1]),
        (None, None, None),
    ],
)
async def test_the_record_takes_the_envelope_span_id_when_the_event_has_none(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    on_event: str | None,
    on_envelope: str | None,
    expected: str | None,
) -> None:
    edge = await make_edge(tmp_path, monkeypatch)
    content = envelope({"prompt": mark()}, span_id=on_envelope)

    response = await edge.post(PUSH, {"event": event(span_id=on_event), "content": content})

    assert response.json()["capture"] == "captured"
    (document,) = edge.documents
    assert document["span_id"] == expected
    (message,) = edge.publisher.messages
    assert message.data["span_id"] == on_event  # the event itself is not changed


# --- 5. content that leaves nothing -------------------------------------------------------------


def _part(part: str, text: str, *, truncated: bool = False) -> dict[str, Any]:
    return {"part": part, "text": text, "truncated": truncated}


@pytest.mark.parametrize("case", ["whitespace", "short_cut", "blank_before_the_guard", "mixed"])
async def test_content_that_leaves_nothing_is_dropped_and_writes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    blank = _part("prompt", " \n\t ")
    at_guard = _part("response", mark().ljust(TRUNCATION_GUARD_CHARS, "x"), truncated=True)
    blank_head = _part("response", " " * 80 + "x" * TRUNCATION_GUARD_CHARS, truncated=True)
    parts = {
        "whitespace": [blank],
        "short_cut": [at_guard],
        "blank_before_the_guard": [blank_head],
        "mixed": [blank, at_guard],
    }[case]
    edge = await make_edge(tmp_path, monkeypatch)

    response = await edge.post(PUSH, push({}, parts=parts))

    assert (response.json()["accepted"], response.json()["capture"]) == (1, "dropped")
    edge.assert_nothing_stored()
    edge.assert_published_clean()
    (message,) = edge.publisher.messages
    assert message.data["payload_ref"] is None
    assert edge.audit.drafts == []
    assert edge.snapshot()["dropped_reasons"] == {"blank_content": 1}
    assert edge.snapshot()["capture_failed"] == {}


async def test_only_the_parts_that_leave_something_are_captured(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    policy = h.policy_doc(parts=["prompt", "response", "tool_input", "tool_output"])
    edge = await make_edge(tmp_path, monkeypatch, policies=[policy])
    parts = [
        _part("prompt", "   "),
        _part("response", mark()),  # short but whole
        _part("tool_input", mark() + "x" * TRUNCATION_GUARD_CHARS, truncated=True),
        _part("tool_output", mark(), truncated=True),
    ]

    response = await edge.post(PUSH, push({}, parts=parts))

    assert response.json()["capture"] == "captured"
    (document,) = edge.documents
    assert [p["part"] for p in document["parts"]] == ["response", "tool_input"]


async def test_blank_content_takes_nothing_from_the_policy_rate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    policy = h.policy_doc(sampling={"rate": 1.0, "max_per_minute": 1})
    edge = await make_edge(tmp_path, monkeypatch, policies=[policy])
    await edge.post(PUSH, push({"prompt": "  "}))
    response = await edge.post(PUSH, push({"prompt": mark()}))
    assert response.json()["capture"] == "captured"
