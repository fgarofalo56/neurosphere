"""An event that would be published with U+0000 is rejected on its own; the rest is accepted."""

from __future__ import annotations

import json
from typing import Any

from neurosphere_core.payload import (
    CLOUDEVENT_TYPE_COST,
    CLOUDEVENT_TYPE_TELEMETRY,
    REQUEST_ID_EXTENSION,
)

from .conftest import SOURCE, TRACE, Harness
from .test_cloudevents import BATCH, ce, cost_data, send, telemetry_data

NUL = "\x00"
INVALID = "invalid_event"


def test_cloudevents_nul_is_a_per_event_rejection(harness: Harness) -> None:
    keyed = cost_data("cost-key")
    keyed["tags"] = {f"a{NUL}b": "x"}
    batch = [
        ce(CLOUDEVENT_TYPE_TELEMETRY, telemetry_data("evt-model", model=f"a{NUL}b")),
        ce(CLOUDEVENT_TYPE_TELEMETRY, telemetry_data(f"evt{NUL}id")),
        ce(CLOUDEVENT_TYPE_TELEMETRY, telemetry_data("evt-agent", external_agent_id=f"a{NUL}")),
        ce(CLOUDEVENT_TYPE_COST, cost_data("cost-ext"), **{REQUEST_ID_EXTENSION: f"r{NUL}"}),
        ce(CLOUDEVENT_TYPE_COST, keyed),
        ce(CLOUDEVENT_TYPE_TELEMETRY, telemetry_data("evt-good")),
    ]

    resp = send(harness, batch, BATCH)

    assert resp.status_code == 202
    body = resp.json()
    assert body["accepted"] == 1
    assert body["rejected"] == [{"index": i, "reason_code": INVALID} for i in range(5)]
    assert [m.event_id for m in harness.publisher.messages] == ["evt-good"]


def _attr(key: str, value: str) -> dict[str, Any]:
    return {"key": key, "value": {"stringValue": value}}


def test_otlp_span_with_nul_is_rejected_alone(harness: Harness) -> None:
    def span(span_id: str, model: str) -> dict[str, Any]:
        return {
            "traceId": TRACE,
            "spanId": span_id,
            "startTimeUnixNano": "1700000000000000000",
            "attributes": [_attr("gen_ai.request.model", model)],
        }

    doc = {
        "resourceSpans": [
            {
                "resource": {"attributes": [_attr("neurosphere.source_id", SOURCE)]},
                "scopeSpans": [
                    {
                        "spans": [
                            span("b7ad6b7169203331", f"a{NUL}b"),
                            span("b7ad6b7169203332", "m-x"),
                        ]
                    }
                ],
            }
        ]
    }

    resp = harness.client.post(
        "/v1/ingest/otlp/traces",
        content=json.dumps(doc),
        headers={"content-type": "application/json", **harness.auth},
    )

    assert resp.status_code == 202, resp.text
    assert resp.json()["accepted"] == 1
    assert resp.json()["rejected"] == [{"index": 0, "reason_code": INVALID}]
    (message,) = harness.publisher.messages
    assert message.data["span_id"] == "b7ad6b7169203332"
