"""Foundry request-log calls (issue 540) reach the aggregates without an agent or trace."""

from __future__ import annotations

import importlib.util
import sys
from datetime import timedelta
from pathlib import Path
from typing import Any

from neurosphere_connector_azure_monitor import map_foundry_request_row

# The sibling module holds the edge and pipeline rig; loaded by path because this directory has no
# package on every collection order.
_PATH = Path(__file__).with_name("test_pipeline_in_process.py")
_SPEC = importlib.util.spec_from_file_location("azure_monitor_ai_pipeline_rig", _PATH)
assert _SPEC is not None and _SPEC.loader is not None
rig: Any = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = rig
_SPEC.loader.exec_module(rig)


def _event(index: int, *, status: int = 200, seconds_later: int = 0) -> Any:
    row = {
        "TimeGenerated": (rig.NOW + timedelta(seconds=seconds_later)).isoformat(),
        "CorrelationId": f"11111111-2222-4333-8444-{index:012d}",
        "DurationMs": 1000 * index,
        "HttpStatus": status,
        "ModelName": "gpt-4.1",
        "ModelVersion": "2025-04-14T00:00:00.0000000Z",
        "PromptTokens": 100,
        "CompletionTokens": 10,
    }
    return map_foundry_request_row(
        row,
        cloud=rig.CLOUD,
        customer_id=rig.CUSTOMER,
        source_id=rig.SOURCE,
        domain_id=rig.DOMAIN,
    )


async def test_calls_without_an_agent_count_in_the_domain_totals_once() -> None:
    world = await rig.make_world()
    edge = rig.Edge()
    events = [_event(1), _event(2), _event(3, status=429)]
    # A repeated log line is the same call.
    result = await edge.post([*events, _event(1)])
    assert not result.rejected
    outcome = await rig.feed(world, edge)
    assert (outcome.accepted, outcome.duplicates) == (3, 1)
    # So is one that a later poll reads with a later time.
    await edge.post([_event(2, seconds_later=5)])
    later = await rig.feed(world, edge, start=4)
    assert (later.accepted, later.duplicates) == (0, 1)
    await world.drain()

    hourly = [
        d.model_dump(mode="json")
        for d in world.store.documents(rig.CUSTOMER).values()
        if d.grain == "hour" and d.domain_id == rig.DOMAIN
    ]
    by_series = {d["series_key"]: d for d in hourly}
    model = by_series["model:azure_openai/gpt-4.1"]
    assert (model["event_count"], model["error_count"]) == (3, 1)
    assert (model["input_tokens"], model["output_tokens"]) == (300, 30)
    assert {"latency", "errors"} <= set(by_series)
    assert world.catalog.stats.agent_drafts_created == 0
    assert not world.harness.quarantine.effects
