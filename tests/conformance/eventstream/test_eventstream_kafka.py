"""PRP-92 item 4: the shared EventConsumer checks and the Kafka cases on a real broker.

The broken twins (commit before the handler, notify before the commit) show that the shared checks
can fail over Kafka, not only over the in-memory stream. See ``kafka_support.py`` for the broker.
"""

from __future__ import annotations

import asyncio
import contextlib
import importlib.util
import sys
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from aiokafka import AIOKafkaConsumer
from aiokafka.abc import ConsumerRebalanceListener
from kafka_support import (
    HARD_TIMEOUT,
    PARTITIONS,
    Cluster,
    cluster,
    eventually,
    fast_consumer,
    kafka_settings,
)
from neurosphere_adapters_kafka.publisher import KafkaPublisher
from neurosphere_core.errors import PayloadTooLargeError
from neurosphere_core.eventstream import (
    BatchCommitted,
    BatchHandler,
    EventBatch,
    EventConsumer,
)
from neurosphere_core.payload import HubMessage, HubMessageKind

pytestmark = pytest.mark.portable

_CHECKS = Path(__file__).resolve().with_name("checks.py")


def _load_checks() -> ModuleType:
    name = "conformance_eventstream_checks_kafka"
    spec = importlib.util.spec_from_file_location(name, _CHECKS)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


checks: Any = _load_checks()

#: How long a rebalance must stay open while a batch is held: five heartbeats of
#: ``fast_consumer``, and well inside its session (3 s) and rebalance (20 s) timeouts.
_HELD_WINDOW = 1.0


@pytest.fixture
async def kafka() -> AsyncIterator[Cluster]:
    async with cluster() as made:
        yield made


class KafkaHarness:
    """One fresh topic and group prefix; ``wrap`` turns the adapter into a broken twin."""

    timeout_seconds = 15.0

    def __init__(
        self,
        broker: Cluster,
        topic: str,
        build: Callable[[str], EventConsumer] | None = None,
    ) -> None:
        self._broker = broker
        self.topic = topic
        self._build = build

    @property
    def partitions(self) -> Sequence[str]:
        return tuple(str(p) for p in range(PARTITIONS))

    async def publish(self, partition_id: str, bodies: Sequence[bytes]) -> None:
        await self._broker.send(self.topic, int(partition_id), bodies)

    def new_consumer(self, group: str) -> EventConsumer:
        name = self._broker.group(group)
        if self._build is not None:
            return self._build(name)
        return fast_consumer(kafka_settings(topic=self.topic), name)


@pytest.fixture
async def harness(kafka: Cluster) -> KafkaHarness:
    return KafkaHarness(kafka, await kafka.topic("events"))


@pytest.mark.parametrize("name", sorted(checks.CHECKS))
async def test_kafka_adapter_passes(name: str, harness: KafkaHarness) -> None:
    async with asyncio.timeout(HARD_TIMEOUT):
        await checks.CHECKS[name](harness)


async def test_after_commit_check_passes_when_the_events_come_in_two_batches(
    harness: KafkaHarness, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(checks, "MAX_BATCH", 1)
    async with asyncio.timeout(HARD_TIMEOUT):
        await checks.CHECKS["on_committed_runs_after_the_commit"](harness)


# Broken twins.


class _CommitsOnFetch(AIOKafkaConsumer):
    """Commits what it fetched before the adapter can hand it to the handler."""

    async def getmany(self, *partitions: Any, timeout_ms: int = 0, max_records: Any = None) -> Any:
        records = await super().getmany(*partitions, timeout_ms=timeout_ms, max_records=max_records)
        offsets = {tp: batch[-1].offset + 1 for tp, batch in records.items() if batch}
        if offsets:
            await self.commit(offsets)
        return records


class _NotifiesBeforeCommit:
    """Calls ``on_committed`` from inside the handler, so before the adapter commits."""

    def __init__(self, inner: EventConsumer) -> None:
        self._inner = inner

    async def run(
        self,
        handler: BatchHandler,
        *,
        max_batch_size: int,
        max_wait_seconds: float,
        on_committed: BatchCommitted | None = None,
    ) -> None:
        async def handle_and_notify(batch: EventBatch) -> None:
            await handler(batch)
            if on_committed is not None:
                await on_committed(batch)

        await self._inner.run(
            handle_and_notify, max_batch_size=max_batch_size, max_wait_seconds=max_wait_seconds
        )

    async def close(self) -> None:
        await self._inner.close()


@pytest.mark.parametrize(
    "name", ["commit_only_after_handler_returns", "redelivery_on_handler_error"]
)
async def test_commit_before_handler_twin_fails(name: str, kafka: Cluster) -> None:
    topic = await kafka.topic("broken-commit")

    def build(group: str) -> EventConsumer:
        return fast_consumer(
            kafka_settings(topic=topic), group, consumer_factory=_commits_on_fetch()
        )

    broken = KafkaHarness(kafka, topic, build)
    broken.timeout_seconds = 4.0
    async with asyncio.timeout(HARD_TIMEOUT):
        with pytest.raises(AssertionError, match=r"expected \d+ events"):
            await checks.CHECKS[name](broken)


def _commits_on_fetch() -> Callable[..., Any]:
    return lambda **options: _CommitsOnFetch(**options)


@pytest.mark.parametrize("batch_size", [3, 1], ids=["one_batch", "split_batches"])
async def test_notify_before_commit_twin_fails(
    batch_size: int, kafka: Cluster, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(checks, "MAX_BATCH", batch_size)
    topic = await kafka.topic("broken-notify")

    def build(group: str) -> EventConsumer:
        return _NotifiesBeforeCommit(fast_consumer(kafka_settings(topic=topic), group))

    async with asyncio.timeout(HARD_TIMEOUT):
        with pytest.raises(AssertionError, match="before the position was committed"):
            await checks.CHECKS["on_committed_runs_after_the_commit"](
                KafkaHarness(kafka, topic, build)
            )


# Kafka cases.


class _Member:
    """One group member running in a task; keeps its client so the assignment can be read."""

    def __init__(
        self,
        topic: str,
        group: str,
        handler: BatchHandler,
        *,
        max_batch_size: int = 2,
        max_wait_seconds: float = 0.05,
        client_type: type[AIOKafkaConsumer] = AIOKafkaConsumer,
    ) -> None:
        self.client: Any = None
        self._client_type = client_type
        self.consumer = fast_consumer(
            kafka_settings(topic=topic), group, consumer_factory=self._factory
        )
        self.task = asyncio.create_task(
            self.consumer.run(
                handler, max_batch_size=max_batch_size, max_wait_seconds=max_wait_seconds
            )
        )

    def _factory(self, **options: Any) -> Any:
        self.client = self._client_type(**options)
        return self.client

    def assigned(self) -> set[int]:
        return set() if self.client is None else {tp.partition for tp in self.client.assignment()}

    async def stop(self) -> None:
        await self.consumer.close()
        await asyncio.wait_for(self.task, 15)

    async def kill(self) -> None:
        self.task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await self.task


class _Journal:
    """What the members did: successful handlings, and any partition held by two at once."""

    def __init__(self) -> None:
        self.done: list[tuple[str, int, int, bytes]] = []  # member, partition, offset, body
        self.readers: dict[str, set[str]] = {}
        self.overlaps: list[str] = []

    def handler(
        self, member: str, before: Callable[[EventBatch], Awaitable[None]] | None = None
    ) -> BatchHandler:
        async def handle(batch: EventBatch) -> None:
            readers = self.readers.setdefault(batch.partition_id, set())
            if readers:
                self.overlaps.append(batch.partition_id)
            readers.add(member)
            try:
                if before is not None:
                    await before(batch)
                await asyncio.sleep(0.01)  # a real handler awaits I/O, so overlap shows
                self.done.extend(
                    (member, int(batch.partition_id), e.sequence_number, e.body)
                    for e in batch.events
                )
            finally:
                readers.discard(member)

        return handle

    def bodies(self, member: str | None = None) -> list[bytes]:
        return [row[3] for row in self.done if member in (None, row[0])]


def _wave(name: str) -> dict[int, list[bytes]]:
    return {p: [f"{name}-{p}-{i}".encode() for i in range(2)] for p in range(PARTITIONS)}


def _flat(wave: dict[int, list[bytes]]) -> set[bytes]:
    return {body for bodies in wave.values() for body in bodies}


async def test_two_members_split_partitions_and_a_leaver_loses_only_its_batch(
    kafka: Cluster,
) -> None:
    topic = await kafka.topic("split")
    group = kafka.group("split")
    journal = _Journal()
    gate, a_entered, b_stuck = asyncio.Event(), asyncio.Event(), asyncio.Event()
    hang_b = False
    hung: list[bytes] = []

    async def hold_a(batch: EventBatch) -> None:
        a_entered.set()
        await gate.wait()

    async def maybe_hang_b(batch: EventBatch) -> None:
        if hang_b:
            hung.extend(e.body for e in batch.events)
            b_stuck.set()
            await asyncio.Event().wait()

    async def all_committed(offset: int) -> bool:
        return await kafka.committed(group) == dict.fromkeys(range(PARTITIONS), offset)

    async with asyncio.timeout(HARD_TIMEOUT):
        first = _wave("one")
        for partition, bodies in first.items():
            await kafka.send(topic, partition, bodies)
        a = _Member(topic, group, journal.handler("a", hold_a))
        b: _Member | None = None
        try:
            await asyncio.wait_for(a_entered.wait(), 15)
            b = _Member(topic, group, journal.handler("b", maybe_hang_b))

            async def rebalancing() -> bool:
                return await kafka.group_state(group) == "PreparingRebalance"

            await eventually(rebalancing, "the second member to trigger a rebalance")
            joined = b
            # Watching for something that must NOT happen, so a bounded wait is right: a member
            # that does not drain rejoins within a heartbeat and the group moves on.
            clock = asyncio.get_running_loop().time
            until = clock() + _HELD_WINDOW
            while True:
                assert not joined.assigned(), "a partition moved while its batch was being handled"
                assert not journal.done and not journal.overlaps, "the held batch moved"
                state = await kafka.group_state(group)
                assert state == "PreparingRebalance", f"the group did not wait: {state}"
                if clock() >= until:
                    break
                await asyncio.sleep(0.05)
            gate.set()
            await eventually(
                lambda: len(a.assigned()) == 2 and len(joined.assigned()) == 2,
                "the partitions to be split",
            )
            assert not a.assigned() & b.assigned()
            await eventually(lambda: _flat(first) <= set(journal.bodies()), "the first wave")
            await eventually(lambda: all_committed(2), "the first wave to be committed")

            hang_b = True
            second = _wave("two")
            of_b = b.assigned()
            of_a = a.assigned()
            for partition, bodies in second.items():
                await kafka.send(topic, partition, bodies)
            await asyncio.wait_for(b_stuck.wait(), 15)
            expected_a = {body for p in of_a for body in second[p]}
            await eventually(lambda: expected_a <= set(journal.bodies("a")), "a's own partitions")
            assert not set(journal.bodies()) & {body for p in of_b for body in second[p]}
            await b.kill()
            await eventually(lambda: all_committed(4), "the survivor to commit everything")
        finally:
            gate.set()
            if b is not None:
                await b.kill()
            await a.stop()

    assert not journal.overlaps, f"two members held a partition: {journal.overlaps}"
    assert hung and set(hung) <= set(journal.bodies("a")), "the lost batch was not redelivered"
    every = journal.bodies()
    assert sorted(every) == sorted(_flat(first) | _flat(second)), "committed work was redone"
    for partition in range(PARTITIONS):
        offsets = [row[2] for row in journal.done if row[1] == partition]
        assert offsets == [0, 1, 2, 3], f"partition {partition} out of order: {offsets}"


class _Recording(ConsumerRebalanceListener):
    """Notes each rebalance callback in ``log``, then hands it to the adapter's listener."""

    def __init__(self, inner: Any, log: list[str]) -> None:
        self._inner = inner
        self._log = log

    async def on_partitions_revoked(  # pyright: ignore[reportIncompatibleMethodOverride]
        self, revoked: Any
    ) -> None:
        self._log.append("revoked")
        await self._inner.on_partitions_revoked(revoked)

    def on_partitions_assigned(self, assigned: Any) -> None:
        self._log.append("assigned")
        self._inner.on_partitions_assigned(assigned)


def _one_poll_client(log: list[str]) -> type[AIOKafkaConsumer]:
    """A client whose first poll returns every partition at once, and that logs rebalances."""

    class _OnePoll(AIOKafkaConsumer):
        filled = False

        def subscribe(self, topics: Any = (), pattern: Any = None, listener: Any = None) -> None:
            super().subscribe(topics, pattern=pattern, listener=_Recording(listener, log))

        async def getmany(
            self, *partitions: Any, timeout_ms: int = 0, max_records: Any = None
        ) -> Any:
            found: dict[Any, Any] = {}
            while True:
                found.update(
                    await super().getmany(
                        *partitions, timeout_ms=timeout_ms, max_records=max_records
                    )
                )
                if self.filled or not found or len(found) == PARTITIONS:
                    self.filled = self.filled or bool(found)
                    return found

    return _OnePoll


async def test_records_fetched_before_a_revocation_are_not_handled_after_it(
    kafka: Cluster,
) -> None:
    """Partitions fetched and still waiting their turn belong to the revoked assignment."""
    topic = await kafka.topic("stale")
    group = kafka.group("stale")
    journal = _Journal()
    gate, entered = asyncio.Event(), asyncio.Event()
    log: list[str] = []  # a's rebalance callbacks and handler calls, in order

    async def hold_first(batch: EventBatch) -> None:
        log.append(f"handled {batch.partition_id}")
        entered.set()
        await gate.wait()

    async with asyncio.timeout(HARD_TIMEOUT):
        wave = _wave("stale")
        for partition, bodies in wave.items():
            await kafka.send(topic, partition, bodies)
        a = _Member(
            topic,
            group,
            journal.handler("a", hold_first),
            max_batch_size=len(_flat(wave)),
            client_type=_one_poll_client(log),
        )
        b: _Member | None = None
        try:
            await asyncio.wait_for(entered.wait(), 15)
            b = _Member(topic, group, journal.handler("b"))
            # The first "revoked" is the initial join.
            await eventually(lambda: log.count("revoked") == 2, "a's partitions to be revoked")
            gate.set()
            await eventually(lambda: _flat(wave) <= set(journal.bodies()), "every record")
        finally:
            gate.set()
            if b is not None:
                await b.stop()
            await a.stop()

    second = [i for i, entry in enumerate(log) if entry == "revoked"][1]
    assert log[second + 1] == "assigned", f"a stale batch was handled after a revocation: {log}"
    assert sorted(journal.bodies()) == sorted(_flat(wave)), "a record was handled twice"


async def test_a_handler_failure_right_after_a_rebalance_does_not_stall(kafka: Cluster) -> None:
    """Regression: a pause taken on a poll that spanned the rebalance was never lifted."""
    topic = await kafka.topic("rebalance-failure")
    group = kafka.group("rebalance-failure")
    failed: set[str] = set()
    handled: set[bytes] = set()

    async def fails_once(batch: EventBatch) -> None:
        if batch.partition_id not in failed:
            failed.add(batch.partition_id)
            raise RuntimeError("first attempt")
        handled.update(e.body for e in batch.events)

    async with asyncio.timeout(HARD_TIMEOUT):
        # A long poll, so the one that was waiting through the rebalance returns the records.
        a = _Member(topic, group, fails_once, max_wait_seconds=5.0)
        b: _Member | None = None
        try:
            await eventually(lambda: len(a.assigned()) == PARTITIONS, "the first assignment")
            b = _Member(topic, group, fails_once, max_wait_seconds=5.0)
            joined = b
            await eventually(
                lambda: len(a.assigned()) == 2 and len(joined.assigned()) == 2,
                "the partitions to be split",
            )
            for partition in range(PARTITIONS):
                await kafka.send(topic, partition, [f"after-{partition}".encode()])
            expected = {f"after-{p}".encode() for p in range(PARTITIONS)}
            await eventually(lambda: expected <= handled, "every partition to be retried", 10)
        finally:
            await a.stop()
            if b is not None:
                await b.stop()
    assert failed == {str(p) for p in range(PARTITIONS)}


async def _consume(topic: str, group: str, count: int) -> list[tuple[str, bytes]]:
    """(offset, body) of the first ``count`` events the group receives, then a clean close."""
    seen: list[tuple[str, bytes]] = []
    enough = asyncio.Event()

    async def handle(batch: EventBatch) -> None:
        seen.extend((e.offset, e.body) for e in batch.events)
        if len(seen) >= count:
            enough.set()

    member = _Member(topic, group, handle, max_batch_size=3)
    try:
        await asyncio.wait_for(enough.wait(), 15)
    finally:
        await member.stop()
    return seen


async def test_restart_resumes_after_last_offset_plus_one_and_a_new_group_starts_earliest(
    kafka: Cluster,
) -> None:
    topic = await kafka.topic("resume")
    group, other = kafka.group("resume"), kafka.group("late")
    old = [f"old-{i}".encode() for i in range(5)]
    new = [f"new-{i}".encode() for i in range(2)]
    async with asyncio.timeout(HARD_TIMEOUT):
        await kafka.send(topic, 0, old)
        await _consume(topic, group, 5)
        assert await kafka.committed(group) == {0: 5}  # the NEXT offset, not the last one read
        await kafka.send(topic, 0, new)
        assert await _consume(topic, group, 2) == [("5", new[0]), ("6", new[1])]
        assert await kafka.committed(group) == {0: 7}
        earliest = await _consume(topic, other, 7)
    assert earliest == [(str(i), body) for i, body in enumerate(old + new)]


async def test_close_during_a_handler_commits_that_batch_and_nothing_else(kafka: Cluster) -> None:
    topic = await kafka.topic("close")
    group = kafka.group("close")
    entered, release = asyncio.Event(), asyncio.Event()
    finished: list[str] = []
    calls: list[str] = []

    async def handle(batch: EventBatch) -> None:
        calls.append(batch.partition_id)
        entered.set()
        await release.wait()
        finished.append(batch.partition_id)

    async with asyncio.timeout(HARD_TIMEOUT):
        for partition in range(PARTITIONS):
            await kafka.send(topic, partition, [b"x", b"y", b"z"])
        member = _Member(topic, group, handle)
        try:
            await asyncio.wait_for(entered.wait(), 15)
            await member.consumer.close()
            done, _ = await asyncio.wait({member.task}, timeout=0.3)
            assert not done, "run returned while the handler was still running"
            assert await kafka.committed(group) == {}
            release.set()
            await asyncio.wait_for(member.task, 15)
        finally:
            release.set()
            await member.kill()
        assert finished == calls and len(calls) == 1
        assert await kafka.committed(group) == {int(calls[0]): 2}


def _message(source: str, number: int, filler: str = "") -> HubMessage:
    return HubMessage(
        kind=HubMessageKind.TELEMETRY,
        event_id=f"evt-{source}-{number}",
        cloud="commercial",
        customer_id="contoso",
        source_id=source,
        producer_id="producer-1",
        received_at="2026-10-01T12:30:00.000Z",
        request_id=None,
        observation_kind="gateway",
        data={"number": number, "filler": filler},
    )


async def test_publisher_keys_values_and_per_key_order(kafka: Cluster) -> None:
    topic = await kafka.topic("publish")
    publisher = KafkaPublisher(kafka_settings(topic=topic))
    first = [_message(s, i) for i in range(5) for s in ("source-a", "source-b")]
    second = [_message("source-a", i) for i in range(5, 8)]
    async with asyncio.timeout(HARD_TIMEOUT):
        try:
            await publisher.publish(first)
            await publisher.publish(second)
        finally:
            await publisher.close()
        records = await kafka.read_all(topic, len(first) + len(second))
    assert len(records) == len(first) + len(second)
    for source in ("source-a", "source-b"):
        sent = [m for m in first + second if m.source_id == source]
        key = sent[0].partition_key().encode()
        got = [r for r in records if r.key == key]
        assert len({r.partition for r in got}) == 1, "one key must stay on one partition"
        assert [r.value for r in sorted(got, key=lambda r: r.offset)] == [
            m.to_bytes() for m in sent
        ]


async def test_refused_record_is_too_large_and_the_next_publish_succeeds(kafka: Cluster) -> None:
    """Regression: a refused batch left the idempotent producer unable to send anything more."""
    topic = await kafka.topic("small", partitions=1, configs={"max.message.bytes": "2000"})
    publisher = KafkaPublisher(kafka_settings(topic=topic))
    before, after = _message("source-a", 1), _message("source-a", 3)
    async with asyncio.timeout(HARD_TIMEOUT):
        try:
            await publisher.publish([before])
            with pytest.raises(PayloadTooLargeError):
                await publisher.publish([_message("source-a", 2, "z" * 5_000)])
            await publisher.publish([after])
        finally:
            await publisher.close()
        records = await kafka.read_all(topic, 2)
    assert [r.value for r in records] == [before.to_bytes(), after.to_bytes()]
