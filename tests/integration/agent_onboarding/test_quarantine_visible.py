"""PRP-79 item 5: a malformed hub message is quarantined and listed by the admin API.

The edge validates events itself (a bad CloudEvent is rejected before the hub), so the only way a
malformed message reaches the worker is a holder of hub credentials publishing straight to the hub,
the same route the ingestion suite uses. The message is valid JSON that is not a hub message:
the worker quarantines it as ``invalid_wire`` and keeps the ids it could read.

Needs the compose stack with the app profile (api + workers) and an operator token (see
``test_quickstart.py``). Never starts compose; the hub, ingestion store and the quarantine container
are the stack's own, so the event id is unique per run:

    uv run pytest -q -m integration tests/integration/agent_onboarding/test_quarantine_visible.py
"""

from __future__ import annotations

import asyncio
import json
import os
import time
import uuid
from collections.abc import Iterator
from typing import Any

import pytest

from integration.ingestion.support import emulator_env, publish_raw

from .onboarding_support import (
    DEV_CUSTOMER,
    DEV_SOURCE,
    QUARANTINE_PATH,
    admin_client,
    api_url,
    require_stack,
)

pytestmark = pytest.mark.integration

WAIT_SECONDS = float(os.environ.get("NS_ONBOARDING_WAIT_SECONDS", "180"))


@pytest.fixture(scope="module")
def client() -> Iterator[Any]:
    base = api_url()
    require_stack(base)
    http = admin_client(base)
    yield http
    http.close()


@pytest.fixture(scope="module")
def emulator() -> Iterator[None]:
    patch = pytest.MonkeyPatch()
    for name, value in emulator_env().items():
        patch.setenv(name, value)
    patch.delenv("NS_CLOUD", raising=False)
    try:
        yield
    finally:
        patch.undo()


def _find(client: Any, event_id: str) -> dict[str, Any] | None:
    cursor: str | None = None
    for _ in range(50):
        query = [("limit", "200")]
        if cursor:
            query.append(("cursor", cursor))
        reply = client.get(QUARANTINE_PATH, query)
        assert reply.status == 200, f"quarantine list answered {reply.status}"
        body = reply.body if isinstance(reply.body, dict) else {}
        for item in body.get("items", []):
            if item.get("event_id") == event_id:
                return dict(item)
        cursor = body.get("next_cursor")
        if not cursor:
            break
    return None


def test_a_malformed_event_is_listed_in_the_quarantine_api(client: Any, emulator: None) -> None:
    event_id = f"quarantine-it-{uuid.uuid4().hex}"
    malformed = {"customer_id": DEV_CUSTOMER, "source_id": DEV_SOURCE, "event_id": event_id}
    asyncio.run(publish_raw([(json.dumps(malformed).encode(), DEV_CUSTOMER)]))

    deadline = time.monotonic() + WAIT_SECONDS
    item = _find(client, event_id)
    while item is None:
        assert time.monotonic() < deadline, "the malformed event never reached quarantine"
        time.sleep(5.0)
        item = _find(client, event_id)
    assert item["reason"] == "invalid_wire"
    assert item["source_id"] == DEV_SOURCE
    assert item["replayed"] is False
    assert item["attempts"] >= 1
