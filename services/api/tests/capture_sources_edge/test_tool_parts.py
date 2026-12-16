"""PRP-111 item 2: OTLP tool attributes as content parts (acceptance criterion 4)."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from interaction_capture_edge import edge_helpers as h  # pyright: ignore[reportMissingImports]
from neurosphere_api.ingest.content_mapping import (
    TOOL_INPUT_ATTRIBUTES,
    TOOL_OUTPUT_ATTRIBUTES,
    extract_tool_parts,
    has_tool_attributes,
)
from neurosphere_core.payload.guard import is_body_field

from .content_route_helpers import Edge, assert_no_issued, make_edge

ROUTE = "/otlp/traces"
(ARGUMENTS,) = TOOL_INPUT_ATTRIBUTES
(RESULT,) = TOOL_OUTPUT_ATTRIBUTES
SPAN_IDS = [f"b7ad6b716920333{i}" for i in range(1, 6)]
ALL_PARTS = ["prompt", "response", "tool_input", "tool_output"]


@pytest.fixture(autouse=True)
def no_generated_value_in_logs(caplog: pytest.LogCaptureFixture) -> Iterator[None]:
    h.ISSUED.clear()
    caplog.set_level(logging.DEBUG)
    yield
    assert_no_issued("\n".join([caplog.text, *(repr(r.__dict__) for r in caplog.records)]))


def _kvlist(**values: str) -> dict[str, Any]:
    return {"kvlistValue": {"values": [h.attr(k, v) for k, v in values.items()]}}


def _texts(span: dict[str, Any]) -> dict[str, str]:
    return {p.part: p.text for p in extract_tool_parts(span)}


# --- extraction ---------------------------------------------------------------------------------


def test_names_are_the_verified_ones_and_not_body_fields() -> None:
    assert (ARGUMENTS, RESULT) == ("gen_ai.tool.call.arguments", "gen_ai.tool.call.result")
    assert not is_body_field(ARGUMENTS)
    assert not is_body_field(RESULT)


def test_both_parts_in_order_from_text_and_structured_values() -> None:
    span = h.span(SPAN_IDS[0], {RESULT: "42"})
    span["attributes"].append({"key": ARGUMENTS, "value": _kvlist(city="Oslo")})
    assert [p.part for p in extract_tool_parts(span)] == ["tool_input", "tool_output"]
    assert _texts(span) == {"tool_input": '{"city":"Oslo"}', "tool_output": "42"}


def test_only_exact_names_on_the_span_itself_are_read() -> None:
    inner = h.attr(ARGUMENTS, "nested")
    span = h.span(SPAN_IDS[0], {ARGUMENTS.upper(): "a", ARGUMENTS + ".x": "b", "x." + RESULT: "c"})
    span["events"] = [{"name": "e", "attributes": [inner]}]
    span["links"] = [{"attributes": [inner]}]
    span["attributes"].append({"key": "other", "value": {"kvlistValue": {"values": [inner]}}})
    assert extract_tool_parts(span) == []
    assert not has_tool_attributes(span)


@pytest.mark.parametrize(
    "span",
    [
        None,
        [],
        "text",
        {},
        {"attributes": None},
        {"attributes": {ARGUMENTS: "x"}},
        {"attributes": [None, 1, {"key": 7}, {"key": ARGUMENTS}]},
        {"attributes": [{"key": ARGUMENTS, "value": {"stringValue": "  "}}]},
    ],
)
def test_odd_shapes_give_no_part(span: Any) -> None:
    assert extract_tool_parts(span) == []


# --- through the route --------------------------------------------------------------------------


async def _send(edge: Edge, spans: list[dict[str, Any]], domain: str | None = h.DOMAIN) -> Any:
    response = await edge.post(ROUTE, h.traces_doc(spans, domain=domain))
    assert response.status_code == 202, response.text
    assert response.json()["accepted"] == len(spans)
    assert_no_issued(response.text)
    edge.assert_published_clean()
    return response.json()


async def test_tool_parts_are_captured_when_the_policy_includes_them(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    edge = await make_edge(tmp_path, monkeypatch, policies=[h.policy_doc(parts=ALL_PARTS)])
    marks = [h.canary() for _ in range(3)]
    attrs = {RESULT: marks[2], "gen_ai.prompt": marks[0], ARGUMENTS: marks[1]}

    await _send(edge, [h.span(SPAN_IDS[0], attrs)])

    (document,) = edge.documents
    assert document["capture_source"] == "otlp_attributes"
    assert [p["part"] for p in document["parts"]] == ["prompt", "tool_input", "tool_output"]
    content = await edge.store.read_content(h.CUSTOMER, h.DOMAIN, document["interaction_id"])
    assert [p.text.root for p in content.parts] == marks
    (message,) = edge.publisher.messages
    assert message.data["payload_ref"]["interaction_id"] == document["interaction_id"]
    assert edge.snapshot()["captured_by_source"] == {"otlp_tool_parts": 1}


async def test_tool_parts_are_not_stored_when_the_policy_leaves_them_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Not even an argument that is itself named like a body field."""
    edge = await make_edge(tmp_path, monkeypatch)  # prompt and response only
    kept, secret_argument = h.canary(), h.canary()
    mixed = h.span(SPAN_IDS[0], {"gen_ai.prompt": kept, RESULT: h.canary()})
    mixed["attributes"].append({"key": ARGUMENTS, "value": _kvlist(prompt=secret_argument)})
    only_tools = h.span(SPAN_IDS[1], {ARGUMENTS: h.canary()})

    await _send(edge, [mixed, only_tools])

    (document,) = edge.documents
    content = await edge.store.read_content(h.CUSTOMER, h.DOMAIN, document["interaction_id"])
    assert [(p.part.root, p.text.root) for p in content.parts] == [("prompt", kept)]
    assert [m.data["payload_ref"] is None for m in edge.publisher.messages] == [False, True]
    assert edge.snapshot()["captured_by_source"] == {}  # no tool part was captured


@pytest.mark.parametrize("case", ["not_attached", "setting_off", "no_domain"])
async def test_no_policy_publishes_no_tool_content(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    edge = await make_edge(
        tmp_path, monkeypatch, attach=case != "not_attached", setting=case != "setting_off"
    )
    spans = [h.span(SPAN_IDS[0], {ARGUMENTS: h.canary(), RESULT: h.canary()})]

    await _send(edge, spans, domain=None if case == "no_domain" else h.DOMAIN)

    (message,) = edge.publisher.messages
    assert message.data["payload_ref"] is None
    if case != "not_attached":
        edge.assert_nothing_stored()


async def test_spans_with_only_tool_parts_take_the_slots_bodies_leave(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    edge = await make_edge(
        tmp_path,
        monkeypatch,
        policies=[h.policy_doc(parts=ALL_PARTS)],
        max_items_per_request=2,
    )
    spans = [
        h.span(SPAN_IDS[0], {}),  # nothing to capture: takes no slot
        h.span(SPAN_IDS[1], {ARGUMENTS: h.canary()}),
        h.span(SPAN_IDS[2], {RESULT: h.canary()}),
        h.span(SPAN_IDS[3], {"gen_ai.prompt": h.canary()}),
        h.span(SPAN_IDS[4], {}),
    ]

    await _send(edge, spans)

    assert {d["span_id"] for d in edge.documents} == {SPAN_IDS[1], SPAN_IDS[3]}
    assert edge.snapshot()["capture_skipped_item_cap"] == 1


async def test_a_cloudevent_is_not_a_span(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    edge = await make_edge(tmp_path, monkeypatch, policies=[h.policy_doc(parts=ALL_PARTS)])
    item = h.ce(h.TELEMETRY_TYPE, h.telemetry_data("evt-1", domain_id=h.DOMAIN))
    item["attributes"] = [h.attr(ARGUMENTS, h.canary())]

    response = await edge.post("/events", item, content_type=h.STRUCTURED)

    assert response.json()["accepted"] == 1
    edge.assert_nothing_stored()
    edge.assert_published_clean()
