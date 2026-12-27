"""PRP-92 item 4: the real ingestion consumer and pipeline over Kafka, with in-memory sinks.

Events go in through ``KafkaPublisher``. See ``kafka_support.py`` for the broker.
"""

from __future__ import annotations

import asyncio
import contextlib
import importlib.util
import sys
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from aiokafka import AIOKafkaConsumer
from aiokafka.errors import CommitFailedError
from kafka_support import (
    HARD_TIMEOUT,
    Cluster,
    cluster,
    eventually,
    fast_consumer,
    kafka_settings,
)
from neurosphere_adapters_kafka.publisher import KafkaPublisher
from neurosphere_core.eventstream import EventBatch
from neurosphere_core.payload import HubMessage
from neurosphere_workers.ingestion.consumer import IngestionConsumer
from neurosphere_workers.ingestion.models import BatchResult
from neurosphere_workers.ingestion.reasons import QuarantineReason

pytestmark = pytest.mark.portable

_SUPPORT = (
    Path(__file__).resolve().parents[3]
    / "services"
    / "workers"
    / "tests"
    / "ingestion"
    / "support.py"
)


def _load_support() -> ModuleType:
    """The ingestion tests' builders, loaded by path: never copied, never a package import."""
    name = "conformance_ingestion_support_kafka"
    spec = importlib.util.spec_from_file_location(name, _SUPPORT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


support: Any = _load_support()


@pytest.fixture
async def kafka() -> AsyncIterator[Cluster]:
    async with cluster() as made:
        yield made


def _event(event_id: str) -> HubMessage:
    return support.hub_message(support.telemetry_at(support.rich_telemetry(), event_id, support.T0))


class _Recording(IngestionConsumer):
    """The real consumer, keeping what each batch came to."""

    def __init__(self, *args: Any) -> None:
        super().__init__(*args)
        self.results: list[BatchResult] = []

    async def handle_batch(self, batch: EventBatch) -> BatchResult | None:
        result = await super().handle_batch(batch)
        if result is not None:
            self.results.append(result)
        return result


class _Ingestion:
    """One running ``IngestionConsumer`` over the Kafka adapter."""

    def __init__(
        self,
        topic: str,
        group: str,
        sinks: Any,
        *,
        consumer_factory: Callable[..., Any] = AIOKafkaConsumer,
        max_batch_size: int = 10,
    ) -> None:
        client = fast_consumer(
            kafka_settings(topic=topic), group, consumer_factory=consumer_factory
        )
        self.consumer = _Recording(
            client,
            sinks.deps(),
            support.settings(max_batch_size=max_batch_size, max_wait_seconds=0.05),
        )
        self.task = asyncio.create_task(self.consumer.run(handle_signals=False))

    @property
    def duplicates(self) -> int:
        return sum(r.duplicates for r in self.consumer.results)

    async def stop(self) -> int:
        self.consumer.request_shutdown()
        return await asyncio.wait_for(self.task, 15)

    async def discard(self) -> None:
        if not self.task.done():
            self.task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self.task


async def _publish(topic: str, *messages: HubMessage) -> None:
    publisher = KafkaPublisher(kafka_settings(topic=topic))
    try:
        for message in messages:  # one record per call, so the wire order is the argument order
            await publisher.publish([message])
    finally:
        await publisher.close()


async def _committed_total(kafka: Cluster, group: str) -> int:
    return sum((await kafka.committed(group)).values())


async def test_producer_retry_has_one_ledger_effect(kafka: Cluster) -> None:
    topic, group = await kafka.topic("retry"), kafka.group("retry")
    sinks = support.Harness()
    event = _event("evt-retry")
    async with asyncio.timeout(HARD_TIMEOUT):
        await _publish(topic, event, event)
        worker = _Ingestion(topic, group, sinks)
        try:

            async def both_committed() -> bool:
                return await _committed_total(kafka, group) == 2

            await eventually(both_committed, "both deliveries to be committed")
            assert await worker.stop() == 0
        finally:
            await worker.discard()
    assert worker.duplicates == 1
    assert len(sinks.ledger.effects) == 1
    assert sinks.ledger.write_calls == 1
    assert not sinks.quarantine.effects


async def test_redelivery_after_a_failed_handler_has_one_ledger_effect(kafka: Cluster) -> None:
    topic, group = await kafka.topic("handler"), kafka.group("handler")
    sinks = support.Harness()
    sinks.ledger.crash_after_next_write()  # the sink took the data, then the handler died
    async with asyncio.timeout(HARD_TIMEOUT):
        await _publish(topic, _event("evt-crash"))
        worker = _Ingestion(topic, group, sinks)
        try:

            async def committed() -> bool:
                return await _committed_total(kafka, group) == 1

            await eventually(committed, "the redelivery to be committed")
            assert await worker.stop() == 0
        finally:
            await worker.discard()
    assert sinks.ledger.write_calls == 2, "the failed batch was not handled again"
    assert len(sinks.ledger.effects) == 1
    assert len(sinks.markers.marked) == 1


class _CommitRefused(AIOKafkaConsumer):
    """Every commit is refused, as when the group has moved the partition elsewhere."""

    async def commit(self, offsets: Any = None) -> None:
        raise CommitFailedError


def _commit_refused(**options: Any) -> Any:
    return _CommitRefused(**options)


async def test_redelivery_after_a_failed_commit_has_one_ledger_effect(kafka: Cluster) -> None:
    topic, group = await kafka.topic("commit"), kafka.group("commit")
    sinks = support.Harness()
    async with asyncio.timeout(HARD_TIMEOUT):
        await _publish(topic, _event("evt-uncommitted"))
        first = _Ingestion(topic, group, sinks, consumer_factory=_commit_refused)
        try:
            await eventually(lambda: first.consumer.results, "the first handling")
            assert await first.stop() == 0
        finally:
            await first.discard()
        assert await kafka.committed(group) == {}

        second = _Ingestion(topic, group, sinks)
        try:

            async def committed() -> bool:
                return await _committed_total(kafka, group) == 1

            await eventually(committed, "the redelivery to be committed")
            assert await second.stop() == 0
        finally:
            await second.discard()
    assert (first.duplicates, second.duplicates) == (0, 1)
    assert sinks.ledger.write_calls == 1
    assert len(sinks.ledger.effects) == 1


async def test_malformed_message_is_quarantined_committed_and_does_not_block(
    kafka: Cluster,
) -> None:
    topic, group = await kafka.topic("malformed"), kafka.group("malformed")
    sinks = support.Harness()
    before, after = _event("evt-before"), _event("evt-after")
    key = before.partition_key().encode()  # same key, so the same partition as the good events
    async with asyncio.timeout(HARD_TIMEOUT):
        await _publish(topic, before)
        await kafka.producer.send_and_wait(topic, value=b"{not json", key=key)
        await _publish(topic, after)
        worker = _Ingestion(topic, group, sinks, max_batch_size=1)
        try:

            async def all_committed() -> bool:
                return list((await kafka.committed(group)).values()) == [3]

            await eventually(all_committed, "the offsets past the malformed message")
            assert await worker.stop() == 0
        finally:
            await worker.discard()
    (record,) = sinks.quarantine.effects.values()
    assert (record.reason, record.offset) == (QuarantineReason.INVALID_WIRE, "1")
    assert sorted(e.message.event_id for e in sinks.ledger.effects.values()) == [
        "evt-after",
        "evt-before",
    ]


async def test_shutdown_drains_the_batch_in_flight_and_commits_only_it(kafka: Cluster) -> None:
    topic, group = await kafka.topic("drain"), kafka.group("drain")
    sinks = support.Harness()
    entered, release = asyncio.Event(), asyncio.Event()
    accept = sinks.ledger.accept

    async def slow_accept(event: Any) -> None:
        entered.set()
        await release.wait()
        await accept(event)

    sinks.ledger.accept = slow_accept
    async with asyncio.timeout(HARD_TIMEOUT):
        await _publish(topic, *[_event(f"evt-drain-{i}") for i in range(3)])
        worker = _Ingestion(topic, group, sinks, max_batch_size=1)
        try:
            await asyncio.wait_for(entered.wait(), 15)
            worker.consumer.request_shutdown()
            done, _ = await asyncio.wait({worker.task}, timeout=0.3)
            assert not done, "run returned while a batch was still being written"
            release.set()
            assert await asyncio.wait_for(worker.task, 15) == 0
        finally:
            release.set()
            await worker.discard()
        assert list((await kafka.committed(group)).values()) == [1]
    assert [e.message.event_id for e in sinks.ledger.effects.values()] == ["evt-drain-0"]
