"""The sink never raises, never blocks and writes once per turn (PRP-134 item 3)."""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import UTC, datetime

import pytest
from neurosphere_core.product_metrics import (
    InMemoryUsageStore,
    NoopUsageSink,
    StoreUsageSink,
    UsageSink,
    outcome_of,
)

CUSTOMER = "cust-sink"
NOW = datetime(2026, 12, 15, 10, 0, tzinfo=UTC)  # 2026-W51


def _sink(store: InMemoryUsageStore, **kw: object) -> StoreUsageSink:
    return StoreUsageSink(store, clock=lambda: NOW, **kw)  # type: ignore[arg-type]


def test_both_sinks_satisfy_the_protocol() -> None:
    assert isinstance(NoopUsageSink(), UsageSink) and isinstance(
        _sink(InMemoryUsageStore()), UsageSink
    )
    NoopUsageSink().record_turn_started(CUSTOMER, "p")
    NoopUsageSink().record_turn_finished(CUSTOMER, "t", "done", 1)


def test_outcome_mapping() -> None:
    assert [outcome_of(n) for n in ("done", "abstain", "denied", "error")] == [
        "done",
        "abstain",
        "denied",
        "error",
    ]
    assert outcome_of("token") is None and outcome_of("context") is None


async def test_a_turn_is_recorded_once_even_when_repeated() -> None:
    store = InMemoryUsageStore()
    sink = _sink(store)
    for _ in range(4):
        sink.record_turn_started(CUSTOMER, "principal-x")
        sink.record_turn_finished(CUSTOMER, "turn-1", "done", 250)
    await sink.drain()
    assert await store.distinct_users(CUSTOMER, "2026-W51") == 1
    stats = await store.turn_stats(CUSTOMER, "2026-W51")
    assert stats.sample_count == 1 and stats.median_ms == 250


async def test_a_failing_store_never_raises_and_is_logged_without_identifiers(
    caplog: pytest.LogCaptureFixture,
) -> None:
    store = InMemoryUsageStore()
    store.fail = RuntimeError("principal-secret leaked in an SDK message")
    sink = _sink(store)
    with caplog.at_level(logging.WARNING, logger="neurosphere_core.product_metrics"):
        sink.record_turn_started(CUSTOMER, "principal-secret")
        sink.record_turn_finished(CUSTOMER, "turn-9", "error", 5)
        await sink.drain()
    assert sink.dropped == 2
    text = " ".join(f"{r.getMessage()} {r.__dict__}" for r in caplog.records)
    assert "principal-secret" not in text and "turn-9" not in text
    assert "write_failed" in text and "RuntimeError" in text


async def test_a_slow_store_does_not_delay_the_caller() -> None:
    store = InMemoryUsageStore()
    store.delay_seconds = 0.5
    sink = _sink(store, write_timeout_seconds=0.05)
    began = time.perf_counter()
    for i in range(20):
        sink.record_turn_started(CUSTOMER, f"p{i}")
        sink.record_turn_finished(CUSTOMER, f"t{i}", "done", 1)
    elapsed = time.perf_counter() - began
    assert elapsed < 0.1
    await sink.drain()
    assert sink.dropped == 40  # timed out, dropped, never raised


async def test_in_flight_writes_are_bounded() -> None:
    store = InMemoryUsageStore()
    store.delay_seconds = 0.2
    sink = _sink(store, max_pending=3, write_timeout_seconds=1.0)
    for i in range(10):
        sink.record_turn_started(CUSTOMER, f"p{i}")
    assert sink.dropped == 7
    await sink.drain()
    assert await store.distinct_users(CUSTOMER, "2026-W51") == 3


def test_no_running_loop_drops_quietly() -> None:
    sink = _sink(InMemoryUsageStore())
    sink.record_turn_started(CUSTOMER, "p")  # called outside a loop: nothing to schedule on
    assert sink.dropped == 1


async def test_unknown_outcomes_and_negative_latency_are_ignored() -> None:
    store = InMemoryUsageStore()
    sink = _sink(store)
    sink.record_turn_finished(CUSTOMER, "t1", "token", 5)
    sink.record_turn_finished(CUSTOMER, "t2", "done", -1)
    await asyncio.sleep(0)
    await sink.drain()
    assert store.documents() == []
