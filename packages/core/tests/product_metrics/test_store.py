"""In-memory usage store: one document per user per week, no identifiers (PRP-134 item 3)."""

from __future__ import annotations

import json

from neurosphere_core.product_metrics import (
    InMemoryUsageStore,
    TurnStats,
    week_digest,
)
from neurosphere_core.product_metrics.store import percentile, summarise_turns

CUSTOMER = "cust-pm"
TTL = 120 * 86_400


async def test_many_turns_by_one_user_make_one_document() -> None:
    store = InMemoryUsageStore()
    digest = week_digest(CUSTOMER, "2026-W50", "user-1")
    assert await store.record_active_user(CUSTOMER, "2026-W50", digest, ttl_seconds=TTL)
    for _ in range(5):
        assert not await store.record_active_user(CUSTOMER, "2026-W50", digest, ttl_seconds=TTL)
    assert await store.distinct_users(CUSTOMER, "2026-W50") == 1


async def test_distinct_users_are_counted_per_week_and_customer() -> None:
    store = InMemoryUsageStore()
    for user in ("u1", "u2", "u3"):
        d = week_digest(CUSTOMER, "2026-W50", user)
        await store.record_active_user(CUSTOMER, "2026-W50", d, ttl_seconds=TTL)
    await store.record_active_user(
        CUSTOMER, "2026-W51", week_digest(CUSTOMER, "2026-W51", "u1"), ttl_seconds=TTL
    )
    await store.record_active_user(
        "other", "2026-W50", week_digest("other", "2026-W50", "u1"), ttl_seconds=TTL
    )
    assert await store.distinct_users(CUSTOMER, "2026-W50") == 3
    assert await store.distinct_users(CUSTOMER, "2026-W51") == 1
    assert await store.distinct_users(CUSTOMER, "2026-W49") == 0


async def test_turn_documents_are_create_only_and_anonymous() -> None:
    store = InMemoryUsageStore()
    assert await store.record_turn(CUSTOMER, "2026-W50", "t1", "done", 120, ttl_seconds=TTL)
    assert not await store.record_turn(CUSTOMER, "2026-W50", "t1", "error", 9, ttl_seconds=TTL)
    stats = await store.turn_stats(CUSTOMER, "2026-W50")
    assert stats.sample_count == 1 and stats.outcomes == {"done": 1} and stats.median_ms == 120


async def test_every_document_carries_a_ttl_and_no_identifier() -> None:
    store = InMemoryUsageStore()
    await store.record_active_user(
        CUSTOMER, "2026-W50", week_digest(CUSTOMER, "2026-W50", "user-secret-1"), ttl_seconds=TTL
    )
    await store.record_turn(CUSTOMER, "2026-W50", "turn-1", "abstain", 50, ttl_seconds=TTL)
    docs = store.documents()
    assert len(docs) == 2 and all(d["ttl"] == TTL for d in docs)
    text = json.dumps(docs)
    assert "user-secret-1" not in text
    allowed = {"id", "customer_id", "doc_type", "week", "ttl", "outcome", "latency_ms"}
    assert all(set(d) <= allowed for d in docs)


def test_percentiles_and_summary() -> None:
    assert percentile([], 50) is None
    assert percentile([5], 95) == 5
    values = list(range(1, 101))
    assert percentile(values, 50) == 50 and percentile(values, 95) == 95
    stats = summarise_turns([("done", 10), ("done", 30), ("error", 20), ("denied", 40)])
    assert stats == TurnStats(
        sample_count=4,
        median_ms=20,
        p95_ms=40,
        outcomes={"done": 2, "denied": 1, "error": 1},
        truncated=False,
    )
    assert summarise_turns([]).median_ms is None
