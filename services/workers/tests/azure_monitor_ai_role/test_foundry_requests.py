"""``read_foundry_requests`` (issue 540): off by default, its own watermark, mapped and posted."""

from __future__ import annotations

from typing import Any

from neurosphere_connector_azure_monitor import SourceKind
from neurosphere_workers.ingestion.azure_monitor_ai.poller import checkpoint_key

from .support import DEPS, NOW, REQS, WS1, FakeConnector, Rig, dep_rows, result

FOUNDRY = SourceKind.FOUNDRY_REQUESTS


def _rows() -> list[dict[str, Any]]:
    good = {
        "source_kind": FOUNDRY.value,
        "source_id": WS1,
        "TimeGenerated": "2026-11-22T10:00:00Z",
        "CorrelationId": "11111111-2222-4333-8444-555555555555",
        "DurationMs": 900,
        "HttpStatus": 200,
        "ModelName": "gpt-4o",
        "ModelVersion": "2024-11-20T00:00:00.0000000Z",
        "PromptTokens": 10,
        "CompletionTokens": 5,
    }
    return [good, {**good, "CorrelationId": None}]


async def test_the_foundry_log_is_not_read_unless_asked() -> None:
    rig = Rig()
    await rig.poller.tick()
    assert [kind for kind, _, _ in rig.connector.calls] == [DEPS, REQS]


async def test_foundry_calls_are_posted_beside_genai_spans() -> None:
    connector = FakeConnector(
        {
            (DEPS, WS1): [result(dep_rows(), next_watermark=NOW)],
            (FOUNDRY, WS1): [result(_rows(), next_watermark=NOW)],
        }
    )
    # The role filter is about spans; it must not drop Foundry rows, which name no role.
    rig = Rig(connector, read_foundry_requests=True, app_role_names="some-other-role")
    await rig.poller.tick()
    assert [kind for kind, _, _ in connector.calls] == [DEPS, REQS, FOUNDRY]
    assert [e["data"]["event_id"] for e in rig.api.events] == [
        "foundry:11111111-2222-4333-8444-555555555555"
    ]
    assert rig.poller.last_status.counts["rows_skipped"] == 7
    assert await rig.checkpoints.get(checkpoint_key(FOUNDRY, WS1)) == NOW.isoformat()
