"""Foundry request log (issue 540): fixed metadata-only query and the row mapping."""

from __future__ import annotations

from typing import Any

import pytest
from neurosphere_connector_azure_monitor import (
    FOUNDRY_REQUEST_COLUMNS,
    GenAiRowSkipped,
    SourceKind,
    map_foundry_request_row,
)
from neurosphere_connector_azure_monitor.queries import APP_INSIGHTS_KINDS, MAX_ROWS, TEMPLATES

CID = "11111111-2222-4333-8444-555555555555"
ARGS: dict[str, Any] = {
    "cloud": "commercial",
    "customer_id": "contoso",
    "source_id": "azure-monitor-ai",
    "domain_id": "dom-1",
}


def row(**changes: Any) -> dict[str, Any]:
    return {
        "TimeGenerated": "2026-12-20T10:00:00.1234567Z",
        "CorrelationId": CID,
        "DurationMs": 1163,
        "HttpStatus": 200,
        "ModelName": "gpt-4.1",
        "ModelVersion": "2025-04-14T00:00:00.0000000Z",
        "PromptTokens": 2587,
        "CompletionTokens": 183,
        **changes,
    }


def test_the_query_is_fixed_and_reads_only_the_request_log() -> None:
    text = TEMPLATES[SourceKind.FOUNDRY_REQUESTS]
    assert SourceKind.FOUNDRY_REQUESTS not in APP_INSIGHTS_KINDS
    assert text.startswith("AzureDiagnostics |")
    assert 'Category == "RequestResponse"' in text and "AzureOpenAIRequestUsage" not in text
    assert "{" not in text and "ago(" not in text
    assert text.endswith(f"| order by TimeGenerated asc | take {MAX_ROWS}")


def test_the_query_never_selects_the_caller_or_the_whole_record() -> None:
    text = TEMPLATES[SourceKind.FOUNDRY_REQUESTS]
    for name in ("callerObjectId", "objectId", "CallerIPAddress", "event_s", "Tenant_s", "path"):
        assert name not in text
    projected = text.split(" | project ", 1)[1].split(" | order by", 1)[0].split(", ")
    assert tuple(projected) == FOUNDRY_REQUEST_COLUMNS


def test_a_call_maps_to_one_model_call_event() -> None:
    event = map_foundry_request_row(row(), **ARGS).model_dump(mode="json", exclude_none=True)
    assert event["event_id"] == f"foundry:{CID}" and event["request_id"] == CID
    assert (event["span_kind"], event["outcome"]) == ("model_call", "success")
    assert (event["provider"], event["model"]) == ("azure_openai", "gpt-4.1")
    assert event["model_version"] == "2025-04-14"
    assert event["duration_ms"] == 1163
    assert event["token_breakdown"] == {"input": 2587, "output": 183}
    assert event["domain_id"] == "dom-1"
    assert "trace_id" not in event and "external_agent_id" not in event


def test_a_repeated_log_line_keeps_the_same_event_id() -> None:
    first = map_foundry_request_row(row(), **ARGS)
    again = map_foundry_request_row(row(TimeGenerated="2026-12-20T10:00:05Z"), **ARGS)
    assert first.event_id == again.event_id


@pytest.mark.parametrize(
    ("status", "outcome"),
    [(200, "success"), (400, "error"), (408, "timeout"), (429, "error"), (None, "unknown")],
)
def test_the_http_status_sets_the_outcome(status: int | None, outcome: str) -> None:
    assert map_foundry_request_row(row(HttpStatus=status), **ARGS).outcome == outcome


def test_missing_values_stay_unknown() -> None:
    event = map_foundry_request_row(
        row(PromptTokens=None, CompletionTokens=None, DurationMs=None, ModelVersion=""), **ARGS
    )
    assert event.token_breakdown is None
    assert event.duration_ms is None and event.model_version is None


@pytest.mark.parametrize("model", ["Llama-4-Scout", "gpt-oss-120b"])
def test_other_models_are_not_labelled_azure_openai(model: str) -> None:
    event = map_foundry_request_row(row(ModelName=model, ModelVersion="1"), **ARGS)
    dumped = event.model_dump(mode="json")
    assert (dumped["provider"], dumped["model_version"]) == ("microsoft_foundry", "1")


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"ModelName": ""}, "no_model"),
        ({"CorrelationId": "not-a-guid"}, "bad_ids"),
        ({"TimeGenerated": "yesterday"}, "bad_time"),
    ],
)
def test_unusable_rows_are_skipped_with_a_reason(changes: dict[str, Any], reason: str) -> None:
    with pytest.raises(GenAiRowSkipped) as caught:
        map_foundry_request_row(row(**changes), **ARGS)
    assert caught.value.reason == reason
