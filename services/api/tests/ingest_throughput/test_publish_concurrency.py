from __future__ import annotations

import asyncio
from typing import Any

import pytest
from neurosphere_api.ingest.publisher import EventHubsPublisher
from neurosphere_core.errors import DependencyTransientError
from neurosphere_core.payload import HubMessage, HubMessageKind


def _msg(source: str, n: int) -> HubMessage:
    return HubMessage(
        kind=HubMessageKind.TELEMETRY,
        event_id=f"evt-{source}-{n}",
        cloud="commercial",
        customer_id="cust-synthetic",
        source_id=source,
        producer_id="prod-synthetic",
        received_at="2026-01-01T00:00:00Z",
        data={"n": n},
    )


class FakeBatch:
    def __init__(self, key: str, capacity: int) -> None:
        self.key = key
        self.capacity = capacity
        self.events: list[Any] = []

    def add(self, event: Any) -> None:
        if len(self.events) >= self.capacity:
            raise ValueError("batch full")
        self.events.append(event)

    def __len__(self) -> int:
        return len(self.events)


class FakeProducer:
    def __init__(self, *, capacity: int = 100, fail_key: str | None = None) -> None:
        self.capacity = capacity
        self.fail_key = fail_key
        self.sent: list[tuple[str, list[bytes]]] = []
        self.active = 0
        self.peak = 0

    async def create_batch(self, *, partition_key: str) -> FakeBatch:
        return FakeBatch(partition_key, self.capacity)

    async def send_batch(self, batch: FakeBatch) -> None:
        self.active += 1
        self.peak = max(self.peak, self.active)
        try:
            await asyncio.sleep(0.01)  # lets sibling groups overlap
            if batch.key == self.fail_key:
                raise ConnectionError("synthetic hub failure")
            self.sent.append((batch.key, [bytes(e.body_as_str(), "utf-8") for e in batch.events]))
        finally:
            self.active -= 1


def _keys(producer: FakeProducer) -> list[str]:
    return [key for key, _ in producer.sent]


def _event_ids(producer: FakeProducer, key: str) -> list[str]:
    ids: list[str] = []
    for sent_key, bodies in producer.sent:
        if sent_key == key:
            ids.extend(HubMessage.from_bytes(body).event_id for body in bodies)
    return ids


def _messages(sources: list[str], per_source: int) -> list[HubMessage]:
    return [_msg(s, n) for n in range(per_source) for s in sources]


async def test_default_is_sequential() -> None:
    producer = FakeProducer()
    publisher = EventHubsPublisher(producer, concurrency=1)
    await publisher.publish(_messages(["a", "b", "c"], 2))
    assert producer.peak == 1
    assert publisher.published == 6


async def test_groups_overlap_up_to_the_bound() -> None:
    producer = FakeProducer()
    publisher = EventHubsPublisher(producer, concurrency=2)
    await publisher.publish(_messages(["a", "b", "c", "d"], 1))
    assert producer.peak == 2
    assert publisher.published == 4


async def test_unbounded_by_group_count_when_bound_is_larger() -> None:
    producer = FakeProducer()
    publisher = EventHubsPublisher(producer, concurrency=10)
    await publisher.publish(_messages(["a", "b", "c"], 1))
    assert producer.peak == 3


async def test_per_key_order_and_batch_order_are_preserved() -> None:
    producer = FakeProducer(capacity=2)  # forces several batches per key
    publisher = EventHubsPublisher(producer, concurrency=4)
    await publisher.publish(_messages(["a", "b"], 5))
    for source in ("a", "b"):
        expected = [f"evt-{source}-{n}" for n in range(5)]
        assert _event_ids(producer, f"cust-synthetic|{source}") == expected
    assert publisher.published == 10


async def test_one_failing_group_raises_transient_and_keeps_accepted_counts() -> None:
    producer = FakeProducer(fail_key="cust-synthetic|b")
    publisher = EventHubsPublisher(producer, concurrency=3)
    with pytest.raises(DependencyTransientError):
        await publisher.publish(_messages(["a", "b", "c"], 2))
    # The healthy groups finished and are counted; the failed group is not.
    assert sorted(set(_keys(producer))) == ["cust-synthetic|a", "cust-synthetic|c"]
    assert publisher.published == 4


async def test_sequential_failure_is_also_translated() -> None:
    producer = FakeProducer(fail_key="cust-synthetic|a")
    publisher = EventHubsPublisher(producer, concurrency=1)
    with pytest.raises(DependencyTransientError):
        await publisher.publish(_messages(["a", "b"], 1))
    assert publisher.published == 0


def test_concurrency_defaults_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NS_INGEST_PUBLISH_CONCURRENCY", "3")
    assert EventHubsPublisher(FakeProducer())._concurrency == 3
    monkeypatch.delenv("NS_INGEST_PUBLISH_CONCURRENCY")
    assert EventHubsPublisher(FakeProducer())._concurrency == 1


def test_non_positive_concurrency_rejected() -> None:
    with pytest.raises(ValueError):
        EventHubsPublisher(FakeProducer(), concurrency=0)
