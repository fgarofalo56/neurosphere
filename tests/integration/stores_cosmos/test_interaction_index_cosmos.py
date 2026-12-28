"""``CosmosInteractionIndex.list_records`` on the emulator with the pinned SDK (issue 411).

The lifecycle listing is the one cross-partition query of the index. It runs with no partition
key, orders by one path and pages with an ``(interaction_id, domain_id)`` cursor.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from azure.cosmos.aio import DatabaseProxy
from neurosphere_contracts.interactions.v1.interaction_record import InteractionRecord
from neurosphere_core.interactions import (
    CosmosInteractionIndex,
    InMemoryInteractionContent,
)
from neurosphere_core.interactions.cosmos_index import (
    create_interaction_index_container,
    list_cursor,
)
from neurosphere_core.interactions.lifecycle_delete import InteractionLifecycleBackend

pytestmark = pytest.mark.integration

_PRINCIPAL = "commercial:acme:entra:principal:p-" + "ab" * 32


def _domain(customer: str, name: str) -> str:
    return f"commercial:{customer}:neurosphere:domain:{name}"


def _record(customer: str, name: str, iid: str, principal: str | None = None) -> InteractionRecord:
    doc: dict[str, Any] = {
        "schema_version": "1.2.0",
        "interaction_id": iid,
        "cloud": "commercial",
        "customer_id": customer,
        "domain_id": _domain(customer, name),
        "source_id": "otel-gateway",
        "event_id": "evt-" + iid[:8],
        "correlation_id": "corr-" + iid[:8],
        "capture_source": "edge_push",
        "occurred_at": "2026-11-20T10:15:00Z",
        "captured_at": "2026-11-20T10:15:01.000000Z",
        "agent_id": f"commercial:{customer}:neurosphere:agent:support-bot",
        "tool_id": None,
        "principal_id": principal,
        "capture_policy_id": "support-capture",
        "capture_policy_version": 2,
        "detector_set_version": "ns-detectors-1.0.0",
        "redaction_state": "redacted",
        "parts": [{"part": "prompt", "char_count": 40, "truncated": False}],
        "content_ref": None,
        "findings_summary": [],
        "sensitivity_categories": [],
        "data_asset_ids": [],
        "expires_at": "2027-02-18T10:15:01.000000Z",
    }
    return InteractionRecord.model_validate(doc)


async def _pages(
    index: CosmosInteractionIndex, limit: int, **filters: str
) -> list[tuple[str, str]]:
    seen: list[tuple[str, str]] = []
    after: str | None = None
    while page := await index.list_records(limit=limit, after=after, **filters):
        assert len(page) <= limit
        seen += [(r.interaction_id.root, r.domain_id.root) for r in page]
        after = list_cursor(page[-1])
    return seen


async def test_list_records_across_partitions(database: DatabaseProxy) -> None:
    index = CosmosInteractionIndex(await create_interaction_index_container(database))
    shared = str(uuid.uuid4())
    records = [_record("acme", name, shared) for name in ("a", "b/x", "b/y", "c")]
    records += [_record("acme", "a", str(uuid.uuid4()), _PRINCIPAL) for _ in range(5)]
    records += [_record("globex", "a", str(uuid.uuid4())) for _ in range(3)]
    for record in records:
        await index.create(record)
    everything = sorted((r.interaction_id.root, r.domain_id.root) for r in records)
    acme = [key for key in everything if ":acme:" in key[1]]
    for limit in (1, 2, 3, 50):
        assert await _pages(index, limit) == everything, limit
        assert await _pages(index, limit, customer_id="acme") == acme, limit
    mine = await _pages(index, 2, customer_id="acme", principal_id=_PRINCIPAL)
    assert len(mine) == 5
    # A bare interaction id is still a cursor: it skips every record with that id.
    rest = await index.list_records(limit=50, after=shared)
    assert [r.interaction_id.root for r in rest] == [i for i, _ in everything if i > shared]


async def test_the_lifecycle_backend_pages_over_a_shared_id(database: DatabaseProxy) -> None:
    index = CosmosInteractionIndex(await create_interaction_index_container(database))
    shared = str(uuid.uuid4())
    for name in ("a", "b", "c"):
        await index.create(_record("acme", name, shared))
    backend = InteractionLifecycleBackend(index, InMemoryInteractionContent(), customer_id="acme")
    seen: list[str] = []
    after: str | None = None
    while page := await backend.page("interaction_content", 2, after):
        seen += [str(doc["id"]) for doc in page]
        after = seen[-1]
    assert seen == [f"{shared}/{_domain('acme', name)}" for name in ("a", "b", "c")]
