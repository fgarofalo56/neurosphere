"""PRP-111 criterion 7: in Government the gateway source captures nothing; SDK and OTLP still do.

The gateway's message log is unverified in Government, so a source registered as ``gateway``
stores nothing on any route even under a matching approved Government policy, and its status
row is ``not_supported``. A Government edge with a Government policy still captures SDK content
(the real SDK) and OTLP tool parts.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Final

import pytest
from neurosphere_api.admin.capture.models import GOVERNMENT_UNVERIFIED, source_views

from . import source_rig as r

GOV: Final = "government"
ROUTES: Final = ("/interactions", "/events", "/otlp/traces")


async def _gov_edge(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str) -> r.Edge:
    edge = await r.make_edge(tmp_path, monkeypatch, kind=kind, cloud=GOV)
    assert edge.domain.startswith("government:")
    return edge


async def _send(edge: r.Edge, route: str, issued: r.Issued) -> None:
    credential = issued.credential()
    if route == "/interactions":
        texts = {"prompt": f"{issued.canary()} {credential}", "response": issued.canary()}
        r.assert_accepted(await edge.post(route, r.gateway_pair(edge, texts)))
    elif route == "/events":
        data = r.telemetry_data(
            "evt-gov-body", cloud=GOV, domain=edge.domain, prompt=f"{issued.canary()} {credential}"
        )
        r.assert_accepted(await edge.post(route, r.cloudevent(data), content_type=r.STRUCTURED))
    else:
        span = r.tool_span(json.dumps({"q": issued.canary()}), issued.canary())
        span["attributes"].append(r.attr("gen_ai.prompt", f"{issued.canary()} {credential}"))
        r.assert_accepted(await edge.post(route, r.traces_doc([span], domain=edge.domain)))


@pytest.mark.parametrize("route", ROUTES)
async def test_a_government_gateway_source_captures_nothing_on_any_route(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, route: str
) -> None:
    edge = await _gov_edge(tmp_path, monkeypatch, "gateway")
    assert edge.capture.active  # the approved Government policy matches this source and domain
    issued = r.Issued()

    await _send(edge, route, issued)

    assert edge.documents == []
    assert edge.blobs == {}
    assert edge.audit.drafts == []
    assert r.published_states(edge) == [None]
    assert edge.snapshot()["captured"] == 0
    assert edge.snapshot()["dropped_reasons"] == {GOVERNMENT_UNVERIFIED: 1}
    for raw in edge.published:
        r.assert_no_leak(raw.decode(), issued.probes(), "a published hub message")
    r.assert_no_leak("\n".join(edge.responses), issued.probes(), "an HTTP answer")
    # The reason code never reaches the producer.
    assert GOVERNMENT_UNVERIFIED not in "\n".join(edge.responses)


def test_the_government_gateway_status_row_is_not_supported() -> None:
    snapshot = {"captured_by_source": {"sdk": 1, "otlp_tool_parts": 1}}
    rows = {row.source: row for row in source_views(None, government=True, snapshot=snapshot)}
    assert set(rows) == {"sdk", "otlp_tool_parts", "gateway_log"}
    assert (rows["gateway_log"].state, rows["gateway_log"].reason) == (
        "not_supported",
        GOVERNMENT_UNVERIFIED,
    )
    assert rows["sdk"].state == rows["otlp_tool_parts"].state == "ok"
    # Also while capture is off: still not supported, never merely disabled.
    off = {row.source: row for row in source_views("setting_off", government=True, snapshot=None)}
    assert off["gateway_log"].state == "not_supported"
    assert off["sdk"].state == "disabled"
    commercial = {row.source: row for row in source_views(None, government=False, snapshot=None)}
    assert commercial["gateway_log"].state == "ok"


async def test_the_sdk_still_captures_in_government(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    edge = await _gov_edge(tmp_path, monkeypatch, "application")
    issued = r.Issued()
    credential = issued.credential()
    with r.sdk_session(edge, monkeypatch):
        outcome = await r.sdk_capture(
            f"{r.trace_hex()}:{r.span_hex()}",
            prompt=f"{issued.canary()} with {credential}",
            response=issued.canary(),
        )
    assert outcome.captured is True
    assert outcome.reason == "captured"
    (document,) = edge.documents
    assert document["cloud"] == GOV
    assert document["capture_source"] == "edge_push"
    stored = await edge.stored_contents()
    r.assert_no_leak("\n".join(stored), issued.credentials, "stored content")
    r.assert_no_leak(edge.wire_text(), issued.credentials, "the SDK wire")
    assert [d.operation for _c, d in edge.audit.drafts] == ["interaction.capture"]


async def test_otlp_tool_parts_still_capture_in_government(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    edge = await _gov_edge(tmp_path, monkeypatch, "application")
    issued = r.Issued()
    credential = issued.credential()
    span = r.tool_span(json.dumps({"q": issued.canary(), "auth": credential}), issued.canary())
    r.assert_accepted(await edge.post("/otlp/traces", r.traces_doc([span], domain=edge.domain)))
    (document,) = edge.documents
    assert document["cloud"] == GOV
    assert document["capture_source"] == "otlp_attributes"
    assert edge.snapshot()["captured_by_source"] == {"otlp_tool_parts": 1}
    stored = await edge.stored_contents()
    r.assert_no_leak("\n".join(stored), issued.credentials, "stored content")
    for raw in edge.published:
        r.assert_no_leak(raw.decode(), issued.probes(), "a published hub message")
