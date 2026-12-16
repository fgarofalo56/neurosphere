"""PRP-111 criterion 9: no log record and no error answer carries content from any capture source.

The log check wraps ``logging.Logger.handle`` for the whole scenario (every logger, every level,
every thread, so the SDK's own loop thread too) and searches message, args, ``exc_info`` and the
record's attributes. The scenarios include the injected key-wrap failure and, for the worker,
a message with a body smuggled back in.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from . import source_rig as r


@pytest.mark.parametrize("mode", r.CAPTURE_MODES)
@pytest.mark.parametrize("source", r.SOURCES)
async def test_no_log_record_carries_captured_content(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, source: str, mode: str
) -> None:
    with r.recording_all_logs(monkeypatch) as records:
        s = await r.run_scenario(source, tmp_path, monkeypatch, capture_on=mode == "capture_on")
        published = s.edge.published
        smuggled = r.with_body(published[0], s.issued, s.credential)
        await r.run_worker([*published, smuggled])
    if s.capture_on:
        # The failure path really ran inside the recorded window.
        assert s.edge.snapshot()["capture_failed"] == {"key_wrap_failed": 1}
    # Non-vacuity: the recorder saw the run's logging (the worker logs its quarantine at least).
    assert len(records) >= 1
    for record in records:
        r.assert_no_leak(r.record_text(record), s.probes, f"log record {record.name}")


def _bad_requests(edge: r.Edge, issued: r.Issued, credential: str) -> list[tuple[str, Any, str]]:
    """``(route, body, content type)`` of requests that fail with content inside them."""
    mark = issued.canary
    good = r.sdk_shaped_pair(edge, {"prompt": f"{mark()} {credential}"})
    broken_event = {**good, "event": {**good["event"], "type": mark()}}
    broken_content = r.sdk_shaped_pair(edge, {"prompt": mark()})
    broken_content["content"]["parts"][0]["part"] = mark()
    wrong_event = r.sdk_shaped_pair(edge, {"prompt": f"{mark()} {credential}"})
    wrong_event["content"]["event_id"] = "evt-other:interaction"
    span = r.tool_span(json.dumps({"q": mark(), "auth": credential}), None)
    span["spanId"] = mark()  # not hex: the span is rejected
    return [
        ("/interactions", b'{"event": {"x": "' + mark().encode() + b'"', r.JSON_TYPE),
        ("/interactions", {**good, "extra": mark()}, r.JSON_TYPE),
        ("/interactions", {"event": mark(), "content": good["content"]}, r.JSON_TYPE),
        ("/interactions", broken_event, r.JSON_TYPE),
        ("/interactions", broken_content, r.JSON_TYPE),
        ("/interactions", wrong_event, r.JSON_TYPE),
        ("/interactions", good, "text/plain"),
        ("/otlp/traces", b'{"resourceSpans": "' + mark().encode(), r.JSON_TYPE),
        ("/otlp/traces", r.traces_doc([span], domain=edge.domain), r.JSON_TYPE),
        ("/capture-scope", {"domain_id": mark(), "source_id": r.SOURCE}, r.JSON_TYPE),
        ("/capture-scope", {"domain_id": edge.domain, "other": mark()}, r.JSON_TYPE),
        ("/capture-scope", {"domain_id": edge.domain, "source_id": mark()}, r.JSON_TYPE),
        (
            "/events",
            {**good["event"], "data": {**good["event"]["data"], "x": mark()}},
            r.STRUCTURED,
        ),
    ]


@pytest.mark.parametrize("kind", ["application", "gateway"])
async def test_error_answers_and_their_logs_carry_no_content(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    edge = await r.make_edge(tmp_path, monkeypatch, kind=kind)
    issued = r.Issued()
    credential = issued.credential()
    statuses: list[int] = []
    with r.recording_all_logs(monkeypatch) as records:
        for route, body, content_type in _bad_requests(edge, issued, credential):
            response = await edge.post(route, body, content_type=content_type)
            statuses.append(response.status_code)
        # A credential that is not the producer's: 401, nothing echoed.
        edge.bind()
        refused = await edge.client.post(
            r.ROUTE_PREFIX + "/interactions",
            content=b"{}",
            headers={
                "content-type": r.JSON_TYPE,
                "authorization": f"Bearer {r.PRODUCER}.{credential}",
            },
        )
        edge.responses.append(refused.text)
        statuses.append(refused.status_code)

    # Non-vacuity: real refusals (422, 403, 401) and accepted-but-dropped answers.
    assert {202, 401, 403, 422} <= set(statuses)
    r.assert_no_leak("\n".join(edge.responses), issued.probes(), "an error answer")
    for record in records:
        r.assert_no_leak(r.record_text(record), issued.probes(), f"log record {record.name}")
    assert edge.documents == []
    assert edge.blobs == {}
    for raw in edge.published:
        r.assert_no_leak(raw.decode(), issued.probes(), "a published hub message")
