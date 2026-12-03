"""PRP-109 item 4b (defect D2): the ingest edge passes the event's agent to the captured record.

A CloudEvents telemetry item with ``canonical_agent_id`` is captured with that ``agent_id`` on
its ``InteractionRecord``; ``agent_version_id`` stays null (telemetry carries no version and the
edge never guesses one). An agent id of another customer or cloud, or of another entity type, is
stored as null and counted; it never fails the capture or the telemetry item.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from .edge_helpers import (
    BATCH,
    CUSTOMER,
    DOMAIN,
    TELEMETRY_TYPE,
    Rig,
    canary,
    ce,
    rig,
    telemetry_data,
)

AGENT = f"commercial:{CUSTOMER}:neurosphere:agent:support-bot"


async def _send(r: Rig, **extra: Any) -> Any:
    data = telemetry_data("evt-agent-1", domain_id=DOMAIN, prompt=f"hello {canary()}", **extra)
    return await r.service.ingest_events(
        r.producer, json.dumps([ce(TELEMETRY_TYPE, data)]).encode(), BATCH
    )


def _only_doc(r: Rig) -> dict[str, Any]:
    assert r.store is not None
    (doc,) = r.store.index_backend.documents.values()
    return doc


async def test_the_events_canonical_agent_id_reaches_the_record(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    r = await rig(tmp_path, monkeypatch)
    result = await _send(r, canonical_agent_id=AGENT)

    assert result.accepted == 1
    (message,) = r.publisher.messages
    assert message.data["payload_ref"]["interaction_id"]
    doc = _only_doc(r)
    assert doc["agent_id"] == AGENT
    assert doc["agent_version_id"] is None
    assert r.capture is not None
    assert r.capture.stats.snapshot()["agent_id_rejected"] == 0


async def test_no_canonical_agent_id_leaves_the_record_without_an_agent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    r = await rig(tmp_path, monkeypatch)
    await _send(r, external_agent_id="ext-support-bot")
    doc = _only_doc(r)
    assert doc.get("agent_id") is None
    assert doc.get("agent_version_id") is None


@pytest.mark.parametrize(
    "agent_id",
    [
        pytest.param("commercial:another-customer:neurosphere:agent:support-bot", id="customer"),
        pytest.param(f"government:{CUSTOMER}:neurosphere:agent:support-bot", id="cloud"),
        pytest.param(f"commercial:{CUSTOMER}:neurosphere:agent_version:v1", id="type"),
    ],
)
async def test_a_foreign_agent_id_is_never_stamped_and_never_fails_the_item(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, agent_id: str
) -> None:
    r = await rig(tmp_path, monkeypatch)
    result = await _send(r, canonical_agent_id=agent_id)

    # The edge accepts the item (the producer's claim is not validated there); capture vets it.
    assert result.accepted == 1
    (message,) = r.publisher.messages
    assert message.data["payload_ref"]["redaction_state"] != "redaction_failed"
    doc = _only_doc(r)
    assert doc.get("agent_id") is None
    assert doc["redaction_state"] != "redaction_failed"
    assert r.capture is not None
    assert r.capture.stats.snapshot()["agent_id_rejected"] == 1
