"""Outbox row TTL follows the effective dedup window (issue 571)."""

from __future__ import annotations

from typing import Any

import pytest
from neurosphere_core.notifications import InMemoryOutboxStore
from neurosphere_core.notifications.cosmos_store import (
    DEDUP_TTL_MARGIN_SECONDS,
    DEFAULT_ROW_TTL_SECONDS,
    MAX_ROW_TTL_SECONDS,
    PARTITION_KEY_PATH,
    CosmosOutboxStore,
)

from .fake_container import FakeContainer
from .helpers import CUSTOMER, DOMAIN_A, OWNER, Rig, make_event

DAY = 24 * 3600


async def _rig(store: object) -> Rig:
    rig = Rig(store)
    await rig.add_channel("chan-a", DOMAIN_A)
    await rig.add_subscription("sub-a", "chan-a", DOMAIN_A)
    rig.grants.grant(OWNER, CUSTOMER, DOMAIN_A, "data.read")
    return rig


def _cosmos() -> tuple[FakeContainer, CosmosOutboxStore]:
    container = FakeContainer((PARTITION_KEY_PATH,))
    return container, CosmosOutboxStore(container)  # type: ignore[arg-type]


async def test_366_day_window_row_outlives_the_window() -> None:
    container, store = _cosmos()
    rig = await _rig(store)
    await rig.publisher.publish(make_event(window=366 * DAY))
    (doc,) = container.docs.values()
    assert doc["ttl"] >= 366 * DAY
    assert doc["ttl"] == 366 * DAY + DEDUP_TTL_MARGIN_SECONDS


async def test_default_window_event_keeps_the_30_day_ttl() -> None:
    container, store = _cosmos()
    rig = await _rig(store)
    await rig.publisher.publish(make_event(window=3600))
    (doc,) = container.docs.values()
    assert doc["ttl"] == DEFAULT_ROW_TTL_SECONDS


async def test_event_without_window_uses_the_retry_policy_window() -> None:
    container, store = _cosmos()
    rig = await _rig(store)
    policy = await rig.registry.retry_policy(CUSTOMER)
    await rig.publisher.publish(make_event(window=None))
    (doc,) = container.docs.values()
    assert doc["ttl"] == max(
        DEFAULT_ROW_TTL_SECONDS, policy.dedup_window_seconds + DEDUP_TTL_MARGIN_SECONDS
    )


async def test_refresh_keeps_the_longer_ttl() -> None:
    container, store = _cosmos()
    rig = await _rig(store)
    await rig.publisher.publish(make_event(window=366 * DAY))
    (entry,) = await store.due(now=rig.clock(), limit=10)
    assert entry.ttl_seconds == 366 * DAY + DEDUP_TTL_MARGIN_SECONDS
    claimed = await rig.outbox.claim(entry)
    assert claimed is not None
    assert container.calls.count("replace_item") == 1
    (doc,) = container.docs.values()
    assert doc["ttl"] == 366 * DAY + DEDUP_TTL_MARGIN_SECONDS
    assert claimed.ttl_seconds == doc["ttl"]


async def test_absurd_window_clamps_and_negative_window_adds_nothing() -> None:
    _, store = _cosmos()
    assert store._ttl_for(10**12) == MAX_ROW_TTL_SECONDS
    assert store._ttl_for(-5) == DEFAULT_ROW_TTL_SECONDS
    assert store._ttl_for(0) == DEFAULT_ROW_TTL_SECONDS
    container: Any = FakeContainer((PARTITION_KEY_PATH,))
    with pytest.raises(ValueError):
        CosmosOutboxStore(container, row_ttl_seconds=MAX_ROW_TTL_SECONDS + 1)


async def test_in_memory_store_is_unchanged_by_the_window() -> None:
    store = InMemoryOutboxStore()
    rig = await _rig(store)
    await rig.publisher.publish(make_event(window=366 * DAY))
    (entry,) = await store.list_deliveries(CUSTOMER)
    assert entry.ttl_seconds is None
