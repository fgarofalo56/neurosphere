"""PRP-111 item 2: ``POST /interactions`` (acceptance criteria 1, 2 and 8, edge side)."""

from __future__ import annotations

import gzip
import json
import logging
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from interaction_capture_edge import edge_helpers as h  # pyright: ignore[reportMissingImports]
from neurosphere_api.ingest import capture as edge_module
from neurosphere_api.ingest.limits import TokenBucketLimiter
from neurosphere_api.ingest.service import IngestService
from neurosphere_core.errors import InvalidSchemaError

from .content_route_helpers import (
    EVENT_ID,
    OFF_MODES,
    PART_NAMES,
    PREFIXES,
    Edge,
    assert_no_issued,
    envelope,
    event,
    make_edge,
    push,
)

ROUTE = "/interactions"
THREE_PARTS = ["prompt", "response", "tool_input"]
THREE_PARTS_POLICY = h.policy_doc(parts=THREE_PARTS)


@pytest.fixture(autouse=True)
def no_generated_value_in_logs(caplog: pytest.LogCaptureFixture) -> Iterator[None]:
    h.ISSUED.clear()
    caplog.set_level(logging.DEBUG)
    yield
    assert_no_issued("\n".join([caplog.text, *(repr(r.__dict__) for r in caplog.records)]))


def _marks() -> dict[str, str]:
    return {name: h.canary() for name in PART_NAMES}


async def _stored_text(edge: Edge, interaction_id: str) -> str:
    content = await edge.store.read_content(h.CUSTOMER, h.DOMAIN, interaction_id)
    return content.model_dump_json()


# --- capture off: the event is accepted, the content goes nowhere -------------------------------


@pytest.mark.parametrize("mode", [None, *sorted(OFF_MODES)])
async def test_capture_off_accepts_the_event_and_never_looks_at_the_content(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str | None
) -> None:
    edge = await make_edge(
        tmp_path, monkeypatch, attach=mode is not None, **OFF_MODES.get(mode or "", {})
    )

    def never(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("content must not be looked at while capture is off")

    monkeypatch.setattr(edge_module, "content_body", never)
    response = await edge.post(ROUTE, push(_marks()))

    assert response.status_code == 202, response.text
    assert response.json() == {
        "accepted": 1,
        "rejected": [],
        "ignored": [],
        "dropped_fields": {},
        "capture": "skipped_no_policy",
    }
    (message,) = edge.publisher.messages
    assert message.data["event_id"] == EVENT_ID
    assert message.data["payload_ref"] is None
    edge.assert_published_clean()
    assert_no_issued(response.text)
    if mode is not None:
        edge.assert_nothing_stored()
        assert edge.snapshot()["skipped_reasons"] == {mode: 1}


@pytest.mark.parametrize(
    ("policy", "extra", "reason"),
    [
        ({}, {"domain_id": h.OTHER_DOMAIN}, "domain_mismatch"),
        ({}, {"domain_id": None}, "domain_missing"),
        ({}, {"source_id": h.OTHER_SOURCE}, "source_mismatch"),
        ({"sampling": {"rate": 1e-9, "max_per_minute": 600}}, {}, "not_sampled"),
    ],
)
async def test_every_matcher_off_reason_is_skipped_no_policy(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    policy: dict[str, Any],
    extra: dict[str, Any],
    reason: str,
) -> None:
    edge = await make_edge(tmp_path, monkeypatch, policies=[h.policy_doc(**policy)])
    body = {"event": event(**extra), "content": envelope(_marks())}

    response = await edge.post(ROUTE, body)

    assert response.status_code == 202, response.text
    assert (response.json()["accepted"], response.json()["capture"]) == (1, "skipped_no_policy")
    assert edge.snapshot()["skipped_reasons"] == {reason: 1}
    edge.assert_nothing_stored()
    edge.assert_published_clean()


# --- capture on ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("kind", "capture_source", "row"),
    [
        ("application", "edge_push", "sdk"),
        ("billing", "edge_push", "sdk"),
        ("gateway", "gateway_log", "gateway_log"),
    ],
)
async def test_only_allowed_parts_are_stored_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str, capture_source: str, row: str
) -> None:
    edge = await make_edge(
        tmp_path,
        monkeypatch,
        policies=[THREE_PARTS_POLICY],
        registration={"sources": {h.SOURCE: kind}},
    )
    marks = _marks()

    response = await edge.post(ROUTE, push(marks))

    assert response.status_code == 202, response.text
    assert (response.json()["accepted"], response.json()["capture"]) == (1, "captured")
    assert_no_issued(response.text)
    (document,) = edge.documents
    assert document["capture_source"] == capture_source
    assert document["event_id"] == EVENT_ID
    assert document["trace_id"] == h.TRACE
    assert [p["part"] for p in document["parts"]] == THREE_PARTS
    (message,) = edge.publisher.messages
    ref = message.data["payload_ref"]
    assert ref["interaction_id"] == document["interaction_id"]
    edge.assert_published_clean()
    stored = await _stored_text(edge, ref["interaction_id"])
    assert {name for name, mark in marks.items() if mark in stored} == set(THREE_PARTS)
    assert edge.snapshot()["captured_by_source"] == {row: 1}
    assert [draft.operation for _, draft in edge.audit.drafts] == ["interaction.capture"]


async def test_the_client_cannot_name_the_capture_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    edge = await make_edge(tmp_path, monkeypatch, registration={"sources": {h.SOURCE: "gateway"}})
    claimed = await edge.post(ROUTE, push(_marks(), capture_source="edge_push"))
    honest = await edge.post(ROUTE, push(_marks()))

    assert claimed.json()["capture"] == "dropped"  # no such envelope member
    assert honest.json()["capture"] == "captured"
    assert [d["capture_source"] for d in edge.documents] == ["gateway_log"]


async def test_credentials_are_redacted_by_the_pipeline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    edge = await make_edge(tmp_path, monkeypatch)
    token = h.github_token()

    response = await edge.post(ROUTE, push({"prompt": f"use {token} please"}))

    assert response.json()["capture"] == "captured"
    (document,) = edge.documents
    stored = await _stored_text(edge, document["interaction_id"])
    assert token not in stored
    assert "[[ns-redacted:" in stored


async def test_an_event_without_a_trace_id_keeps_its_null(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    edge = await make_edge(tmp_path, monkeypatch)
    body = {"event": event(trace_id=None), "content": envelope({"prompt": h.canary()})}

    response = await edge.post(ROUTE, body)

    assert response.json()["capture"] == "captured"
    (document,) = edge.documents
    assert document["trace_id"] is None
    (message,) = edge.publisher.messages
    assert message.data["trace_id"] is None


async def test_body_fields_of_the_event_are_dropped_not_captured(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    edge = await make_edge(tmp_path, monkeypatch)
    inline, pushed = h.canary(), h.canary()
    body = {"event": event(prompt=inline), "content": envelope({"response": pushed})}

    response = await edge.post(ROUTE, body)

    assert response.json()["dropped_fields"] == {"prompt": 1}
    assert response.json()["capture"] == "captured"
    (document,) = edge.documents
    stored = await _stored_text(edge, document["interaction_id"])
    assert pushed in stored
    assert inline not in stored
    edge.assert_published_clean()


# --- a problem with the content never costs the telemetry ---------------------------------------


def _without(doc: dict[str, Any], key: str) -> dict[str, Any]:
    return {k: v for k, v in doc.items() if k != key}


def _bad_contents() -> dict[str, tuple[Any, str]]:
    mark = {"prompt": h.canary()}
    good = envelope(mark)
    return {
        "null": (None, "envelope_invalid"),
        "text": (h.canary(), "envelope_invalid"),
        "list": ([h.canary()], "envelope_invalid"),
        "no_event_id": (_without(good, "event_id"), "envelope_invalid"),
        "no_trace_id": (_without(good, "trace_id"), "envelope_invalid"),
        "unknown_part": (envelope({"notes": h.canary()}), "envelope_invalid"),
        "extra_member": (envelope(mark, note=h.canary()), "envelope_invalid"),
        "control_char": (envelope({"prompt": h.canary() + chr(0)}), "envelope_invalid"),
        "lone_surrogate": (envelope({"prompt": h.canary() + chr(0xD800)}), "envelope_invalid"),
        "too_long": (envelope({"prompt": h.canary() + "x" * 32768}), "envelope_invalid"),
        "event_id": (envelope(mark, event_id="evt-other"), "event_id_mismatch"),
        "cloud": (envelope(mark, cloud="government"), "cloud_mismatch"),
        # The producer owns this source too; it still is not the event's.
        "source": (envelope(mark, source_id=h.OTHER_SOURCE), "source_id_mismatch"),
        "trace": (envelope(mark, trace_id="b" * 32), "trace_id_mismatch"),
        "duplicate": (envelope({}, parts=good["parts"] * 2), "duplicate_part"),
        "not_allowed": (envelope({"tool_output": h.canary()}), "no_allowed_part"),
    }


@pytest.mark.parametrize("case", sorted(_bad_contents()))
async def test_bad_content_is_dropped_and_counted_and_the_event_is_accepted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    content, reason = _bad_contents()[case]
    edge = await make_edge(tmp_path, monkeypatch)

    response = await edge.post(ROUTE, {"event": event(), "content": content})

    assert response.status_code == 202, response.text
    assert (response.json()["accepted"], response.json()["capture"]) == (1, "dropped")
    assert edge.snapshot()["dropped_reasons"] == {reason: 1}
    (message,) = edge.publisher.messages
    assert message.data["payload_ref"] is None
    edge.assert_nothing_stored()
    edge.assert_published_clean()
    assert_no_issued(response.text)


async def test_missing_content_is_a_content_problem(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    edge = await make_edge(tmp_path, monkeypatch)
    response = await edge.post(ROUTE, {"event": event()})
    assert response.status_code == 202, response.text
    assert (response.json()["accepted"], response.json()["capture"]) == (1, "dropped")


@pytest.mark.parametrize("limit", ["rate", "queue"])
async def test_shedding_is_reported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, limit: str
) -> None:
    policy = h.policy_doc(sampling={"rate": 1.0, "max_per_minute": 1})
    edge = await make_edge(tmp_path, monkeypatch, policies=[policy])
    assert edge.capture is not None
    if limit == "queue":
        monkeypatch.setattr(edge.capture.pipeline, "_in_flight", 10_000)
    else:
        first = await edge.post(ROUTE, push({"prompt": h.canary()}))
        assert first.json()["capture"] == "captured"
    stored = len(edge.documents)

    response = await edge.post(ROUTE, push({"prompt": h.canary()}))

    assert (response.json()["accepted"], response.json()["capture"]) == (1, "shed")
    assert edge.snapshot()["shed_reasons"] == {limit: 1}
    assert len(edge.documents) == stored
    assert edge.publisher.messages[-1].data["payload_ref"] is None


async def test_a_pipeline_failure_is_reported_with_a_redaction_failed_reference(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    edge = await make_edge(tmp_path, monkeypatch)
    edge.audit.fail = True

    response = await edge.post(ROUTE, push({"prompt": h.canary()}))

    assert (response.json()["accepted"], response.json()["capture"]) == (1, "failed")
    (message,) = edge.publisher.messages
    assert message.data["payload_ref"]["redaction_state"] == "redaction_failed"
    assert edge.store.content_backend.blobs == {}
    assert edge.snapshot()["captured_by_source"] == {}


async def test_an_edge_error_is_failed_and_the_event_is_accepted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError(h.ISSUED[-1])  # an exception that quotes content

    monkeypatch.setattr(edge_module, "capture_target_for", broken)
    edge = await make_edge(tmp_path, monkeypatch)

    response = await edge.post(ROUTE, push({"prompt": h.canary()}))

    assert (response.json()["accepted"], response.json()["capture"]) == (1, "failed")
    assert edge.snapshot()["capture_failed"] == {"edge_error": 1}
    assert_no_issued(response.text)


async def test_a_zero_item_cap_captures_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    edge = await make_edge(tmp_path, monkeypatch, max_items_per_request=0)
    response = await edge.post(ROUTE, push({"prompt": h.canary()}))
    assert response.json()["capture"] == "dropped"
    assert edge.snapshot()["capture_skipped_item_cap"] == 1
    edge.assert_nothing_stored()


# --- problems with the event or the document ----------------------------------------------------


async def test_a_cost_event_is_rejected(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    edge = await make_edge(tmp_path, monkeypatch)
    cost = h.ce(h.COST_TYPE, h.cost_data("cost-1"))

    response = await edge.post(ROUTE, {"event": cost, "content": envelope(_marks())})

    assert response.status_code == 202, response.text
    body = response.json()
    assert body["accepted"] == 0
    assert body["rejected"] == [{"index": 0, "reason_code": "unsupported_event_type"}]
    assert body["capture"] == "dropped"
    assert edge.snapshot()["dropped_reasons"] == {"event_rejected": 1}
    assert edge.publisher.messages == []
    edge.assert_nothing_stored()


async def test_an_invalid_event_is_rejected_and_its_content_dropped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    edge = await make_edge(tmp_path, monkeypatch)
    response = await edge.post(
        ROUTE, {"event": event(event_time="yesterday"), "content": envelope(_marks())}
    )
    assert response.json()["rejected"] == [{"index": 0, "reason_code": "invalid_event"}]
    assert response.json()["capture"] == "dropped"
    edge.assert_nothing_stored()


@pytest.mark.parametrize(
    "shape", ["list", "no_event", "event_list", "event_text", "extra_member", "bare_envelope"]
)
async def test_a_wrong_outer_shape_is_an_invalid_envelope_without_an_echo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, shape: str
) -> None:
    edge = await make_edge(tmp_path, monkeypatch)
    good = push(_marks())
    body: Any = {
        "list": [good],
        "no_event": _without(good, "event"),
        "event_list": {**good, "event": [event()]},
        "event_text": {**good, "event": h.canary()},
        "extra_member": {**good, "note": h.canary()},
        "bare_envelope": good["content"],
    }[shape]

    response = await edge.post(ROUTE, body)

    assert response.status_code == 422
    assert response.json()["reason"] == "invalid_envelope"
    assert_no_issued(response.text)
    assert edge.publisher.messages == []
    edge.assert_nothing_stored()


async def test_malformed_json_keeps_no_copy_of_the_document(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    edge = await make_edge(tmp_path, monkeypatch)
    raw = json.dumps(push(_marks())).encode()[:-1]

    response = await edge.post(ROUTE, raw)
    with pytest.raises(InvalidSchemaError) as caught:
        await edge.service.ingest_with_content(edge.producer, raw)

    assert response.status_code == 422
    assert response.json()["reason"] == "malformed_json"
    assert_no_issued(response.text)
    # ``JSONDecodeError.doc`` is the whole body: it must not travel with the error.
    assert caught.value.__cause__ is None
    assert caught.value.__context__ is None


async def test_limits_media_type_and_gzip_are_those_of_the_other_routes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    edge = await make_edge(tmp_path, monkeypatch)
    body = push({"prompt": h.canary()})
    deep = b'{"event":{},"content":' + b"[" * 40 + b"]" * 40 + b"}"

    wrong_type = await edge.post(ROUTE, body, content_type=h.STRUCTURED)
    too_deep = await edge.post(ROUTE, deep)
    monkeypatch.setattr(
        edge.service, "settings", edge.service.settings.model_copy(update={"max_body_bytes": 64})
    )
    too_large = await edge.post(ROUTE, body)
    monkeypatch.undo()
    packed = await edge.post(
        ROUTE, gzip.compress(json.dumps(body).encode()), content_encoding="gzip"
    )

    assert wrong_type.json()["reason"] == "unsupported_media_type"
    assert too_deep.json()["reason"] == "depth_exceeded"
    assert too_large.json()["reason"] == "body_too_large"
    assert packed.status_code == 202, packed.text
    assert packed.json()["capture"] == "captured"


# --- authentication, cloud and rate limit, in both prefix forms ---------------------------------


@pytest.mark.parametrize("prefix", PREFIXES)
@pytest.mark.parametrize("route", ["/interactions", "/capture-scope"])
async def test_no_credential_is_the_same_401_as_events(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, prefix: str, route: str
) -> None:
    edge = await make_edge(tmp_path, monkeypatch)
    for authorization in ("", "Bearer nope.nope"):
        headers = {"authorization": authorization, "x_correlation_id": "corr-synthetic"}
        refused = await edge.post(route, push(_marks()), prefix=prefix, **headers)
        events = await edge.post("/events", {}, prefix=prefix, **headers)
        assert refused.status_code == events.status_code == 401
        expected = {**events.json(), "instance": None}
        assert {**refused.json(), "instance": None} == expected


@pytest.mark.parametrize("prefix", PREFIXES)
@pytest.mark.parametrize("route", ["/interactions", "/capture-scope"])
async def test_a_producer_of_another_cloud_is_403(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, prefix: str, route: str
) -> None:
    edge = await make_edge(tmp_path, monkeypatch, registration={"cloud": "government"})
    response = await edge.post(route, push(_marks()), prefix=prefix)
    assert response.status_code == 403
    assert response.json()["reason"] == "cloud_mismatch"
    assert edge.publisher.messages == []


@pytest.mark.parametrize("prefix", PREFIXES)
@pytest.mark.parametrize("route", ["/interactions", "/capture-scope"])
async def test_the_producer_rate_limit_applies(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, prefix: str, route: str
) -> None:
    edge = await make_edge(tmp_path, monkeypatch)
    service: IngestService = edge.service
    monkeypatch.setattr(service, "_limiter", TokenBucketLimiter(0.001, 1))
    body = push(_marks()) if route == ROUTE else {"domain_id": h.DOMAIN, "source_id": h.SOURCE}
    first = await edge.post(route, body, prefix=prefix)
    second = await edge.post(route, body, prefix=prefix)
    assert first.status_code in (200, 202)
    assert second.status_code == 429
    assert second.json()["reason"] == "rate_limited"


async def test_a_claim_mismatch_in_the_event_is_403_and_stores_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    edge = await make_edge(tmp_path, monkeypatch)
    body = {"event": event(customer_id="cust-other"), "content": envelope(_marks())}
    response = await edge.post(ROUTE, body)
    assert response.status_code == 403
    assert response.json()["reason"] == "claim_mismatch"
    assert edge.publisher.messages == []
    edge.assert_nothing_stored()
