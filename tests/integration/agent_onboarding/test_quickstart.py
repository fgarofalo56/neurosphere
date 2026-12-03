"""PRP-79 item 5: run the quickstart snippet verbatim against the local compose stack.

Needs ``docker compose --profile app up`` (api + workers) and an operator token for the catalog read
(``NS_DEMO_CHECK_TOKEN_FILE`` or ``NS_ENTRA_TENANT_ID``/``NS_ENTRA_CLIENT_ID`` plus ``az login``,
exactly as ``tests/integration/real_stack/test_demo_profile.py``):

    uv run pytest -q -m integration tests/integration/agent_onboarding/test_quickstart.py

Skips (with the reason shown) when the stack or the token is missing. It never starts compose.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
import uuid
from collections.abc import Iterator
from typing import Any

import pytest

from .onboarding_support import (
    ENTITIES_PATH,
    REPO_ROOT,
    admin_client,
    api_url,
    dev_token,
    extract_snippet,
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


def _draft_agent_ids(client: Any) -> set[str]:
    found: set[str] = set()
    cursor: str | None = None
    for _ in range(20):
        query = [("entity_type", "agent"), ("lifecycle", "draft"), ("page_size", "200")]
        if cursor:
            query.append(("cursor", cursor))
        reply = client.get(ENTITIES_PATH, query)
        assert reply.status == 200, reply.status
        body = reply.body if isinstance(reply.body, dict) else {}
        found.update(str(i.get("id", "")).rsplit(":", 1)[-1] for i in body.get("items", []))
        cursor = body.get("next_cursor")
        if not cursor:
            break
    return found


def test_the_quickstart_snippet_reaches_the_edge_and_creates_a_draft_agent(client: Any) -> None:
    agent_id = f"quickstart-{uuid.uuid4().hex[:8]}"
    env = {
        **os.environ,
        "NS_AGENT_ID": agent_id,
        "NS_AGENT_INGEST_URL": api_url(),
        "NS_AGENT_INGEST_TOKEN": dev_token(),  # built at runtime from the runbook, never printed
    }
    done = subprocess.run(
        [sys.executable, "-c", extract_snippet()],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    # The snippet exits non-zero when verify_connection is not ok, so 0 means the edge answered 202.
    assert done.returncode == 0, f"snippet failed: {done.stdout[-400:]!r} {done.stderr[-400:]!r}"
    assert "connection: True ok" in done.stdout

    deadline = time.monotonic() + WAIT_SECONDS
    while agent_id not in _draft_agent_ids(client):
        assert time.monotonic() < deadline, f"agent {agent_id} never appeared as a draft"
        time.sleep(5.0)
