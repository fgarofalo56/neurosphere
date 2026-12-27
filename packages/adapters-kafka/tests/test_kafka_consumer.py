"""KafkaEventConsumer over a stub client: commit order, rewind, rebalance and shutdown."""

from __future__ import annotations

import asyncio
import contextlib
import itertools
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import pytest
from aiokafka import TopicPartition
from aiokafka import errors as kafka
from neurosphere_adapters_kafka.consumer import MAX_POLL_INTERVAL_MS, KafkaEventConsumer
from neurosphere_adapters_kafka.settings import KafkaSettings
from neurosphere_core.errors import DependencyTransientError, ForbiddenError
from neurosphere_core.eventstream import EventBatch, EventConsumer

P0 = TopicPartition("telemetry", 0)
P1 = TopicPartition("telemetry", 1)


@dataclass
class Record:
    offset: int
    value: bytes | None
    timestamp: int = 1_700_000_000_000


class StubClient:
    """The slice of ``AIOKafkaConsumer`` the adapter uses, with real position bookkeeping."""

    def __init__(self, **options: Any) -> None:
        self.options = options
        self.logs: dict[TopicPartition, list[Record]] = {P0: [], P1: []}
        self.committed: dict[TopicPartition, int] = {}
        self.positions: dict[TopicPartition, int] = {}
        self.assigned = {P0, P1}
        self.paused_now: set[TopicPartition] = set()
        self.calls: list[tuple[str, Any]] = []
        self.commit_errors: list[BaseException] = []
        self.poll_errors: list[BaseException] = []
        self.start_error: BaseException | None = None
        self.hang_start = False
        self.listener: Any = None
        self.stopped = False

    def add(self, partition: TopicPartition, *bodies: bytes) -> None:
        log = self.logs[partition]
        base = len(log)
        log.extend(Record(base + i, body) for i, body in enumerate(bodies))

    def subscribe(self, topics: list[str], listener: Any) -> None:
        self.calls.append(("subscribe", tuple(topics)))
        self.listener = listener

    async def start(self) -> None:
        if self.hang_start:
            await asyncio.Event().wait()
        if self.start_error is not None:
            raise self.start_error

    async def stop(self) -> None:
        self.stopped = True

    async def getmany(
        self, *, timeout_ms: int, max_records: int
    ) -> dict[TopicPartition, list[Record]]:
        if self.poll_errors:
            raise self.poll_errors.pop(0)
        out: dict[TopicPartition, list[Record]] = {}
        room = max_records
        for tp in sorted(self.assigned - self.paused_now):
            start = self.positions.get(tp, self.committed.get(tp, 0))
            found = self.logs[tp][start : start + room]
            if found:
                out[tp] = found
                self.positions[tp] = start + len(found)
                room -= len(found)
            if room == 0:
                break
        if not out:
            await asyncio.sleep(min(timeout_ms / 1000, 0.01))
        return out

    def assignment(self) -> set[TopicPartition]:
        return set(self.assigned)

    def seek(self, tp: TopicPartition, offset: int) -> None:
        self.calls.append(("seek", (tp.partition, offset)))
        self.positions[tp] = offset

    def pause(self, tp: TopicPartition) -> None:
        self.calls.append(("pause", tp.partition))
        self.paused_now.add(tp)

    def resume(self, tp: TopicPartition) -> None:
        self.calls.append(("resume", tp.partition))
        self.paused_now.discard(tp)

    async def commit(self, offsets: dict[TopicPartition, int]) -> None:
        if self.commit_errors:
            raise self.commit_errors.pop(0)
        for tp, offset in offsets.items():
            self.calls.append(("commit", (tp.partition, offset)))
            self.committed[tp] = offset

    async def rebalance(self) -> None:
        """An eager rebalance that keeps the assignment: positions restart at the commits."""
        await self.listener.on_partitions_revoked(set(self.assigned))
        self.positions.clear()
        self.paused_now.clear()
        self.listener.on_partitions_assigned(set(self.assigned))

    def of(self, name: str) -> list[Any]:
        return [value for call, value in self.calls if call == name]


def settings() -> KafkaSettings:
    return KafkaSettings(environment="local", bootstrap_servers="127.0.0.1:29092")


def build(client: StubClient, **kwargs: Any) -> KafkaEventConsumer:
    def factory(**options: Any) -> StubClient:
        client.options = options
        client.calls.append(("built", None))
        return client

    kwargs.setdefault("backoff_base_seconds", 0.01)
    return KafkaEventConsumer(settings(), consumer_factory=factory, **kwargs)


async def until(condition: Callable[[], object]) -> None:
    async with asyncio.timeout(5):
        while not condition():  # noqa: ASYNC110 - polling stub state
            await asyncio.sleep(0.002)


def start(
    consumer: KafkaEventConsumer, handler: Any, *, size: int = 10, on_committed: Any = None
) -> asyncio.Task[None]:
    return asyncio.create_task(
        consumer.run(handler, max_batch_size=size, max_wait_seconds=0.02, on_committed=on_committed)
    )


async def stop(consumer: KafkaEventConsumer, task: asyncio.Task[None]) -> None:
    await consumer.close()
    await asyncio.wait_for(task, 5)


async def test_handler_then_commit_then_notify() -> None:
    client = StubClient()
    client.add(P1, b"a", b"b", b"c")
    consumer = build(client)
    assert isinstance(consumer, EventConsumer)
    seen: list[EventBatch] = []
    order: list[str] = []

    async def handler(batch: EventBatch) -> None:
        assert not client.of("commit"), "committed before the handler returned"
        seen.append(batch)
        order.append("handled")

    async def notified(batch: EventBatch) -> None:
        assert client.of("commit") == [(1, 3)]
        assert batch is seen[0]
        order.append("notified")

    task = start(consumer, handler, on_committed=notified)
    await until(lambda: len(order) == 2)
    await stop(consumer, task)
    assert order == ["handled", "notified"]
    assert client.of("commit") == [(1, 3)], "the committed offset is last + 1"
    batch = seen[0]
    assert batch.partition_id == "1"
    assert [(e.offset, e.sequence_number, e.body) for e in batch.events] == [
        ("0", 0, b"a"),
        ("1", 1, b"b"),
        ("2", 2, b"c"),
    ]
    assert batch.events[0].enqueued_time == datetime.fromtimestamp(1_700_000_000, UTC)
    assert client.stopped


async def test_group_options_and_subscription() -> None:
    client = StubClient()
    consumer = build(client, group_id="workers")
    task = start(consumer, _ignore)
    await until(lambda: client.of("subscribe"))
    await stop(consumer, task)
    assert client.of("subscribe") == [("telemetry",)]
    assert client.options["group_id"] == "workers"
    assert client.options["enable_auto_commit"] is False
    assert client.options["auto_offset_reset"] == "earliest"
    assert client.options["max_poll_interval_ms"] == MAX_POLL_INTERVAL_MS
    assert client.options["rebalance_timeout_ms"] == MAX_POLL_INTERVAL_MS
    assert client.options["security_protocol"] == "PLAINTEXT"


async def _ignore(batch: EventBatch) -> None:
    return None


async def test_batches_hold_one_partition_and_at_most_the_size() -> None:
    client = StubClient()
    client.add(P0, b"1", b"2", b"3", b"4", b"5")
    client.add(P1, b"6", b"7")
    consumer = build(client)
    batches: list[tuple[str, int]] = []

    async def handler(batch: EventBatch) -> None:
        batches.append((batch.partition_id, len(batch.events)))

    task = start(consumer, handler, size=3)
    await until(lambda: sum(n for _, n in batches) == 7)
    await stop(consumer, task)
    assert all(n <= 3 for _, n in batches)
    assert client.committed == {P0: 5, P1: 2}


async def test_handler_error_rewinds_redelivers_and_spares_other_partitions(
    caplog: pytest.LogCaptureFixture,
) -> None:
    client = StubClient()
    client.add(P0, b"bad", b"more")
    client.add(P1, b"good")
    consumer = build(client)
    attempts: list[list[bytes]] = []
    handled: list[bytes] = []
    notified: list[str] = []

    async def handler(batch: EventBatch) -> None:
        bodies = [e.body for e in batch.events]
        if batch.partition_id == "0":
            attempts.append(bodies)
            raise ValueError("payload-secret")
        handled.extend(bodies)

    async def note(batch: EventBatch) -> None:
        notified.append(batch.partition_id)

    with caplog.at_level(logging.WARNING):
        task = start(consumer, handler, on_committed=note)
        await until(lambda: len(attempts) >= 3)
        client.add(P1, b"later")
        await until(lambda: b"later" in handled)
        await stop(consumer, task)
    assert all(a == [b"bad", b"more"] for a in attempts), "redelivery starts at the failed events"
    assert P0 not in client.committed
    assert client.committed[P1] == 2
    assert notified == ["1", "1"]
    assert client.of("seek")[0] == (0, 0)
    assert client.of("pause") and client.of("resume")
    assert "payload-secret" not in caplog.text


async def test_backoff_doubles_up_to_the_bound() -> None:
    client = StubClient()
    client.add(P0, b"x")
    consumer = build(client, backoff_base_seconds=0.02, backoff_max_seconds=0.08)
    times: list[float] = []

    async def handler(batch: EventBatch) -> None:
        times.append(asyncio.get_running_loop().time())
        raise ValueError

    task = start(consumer, handler)
    await until(lambda: len(times) >= 5)
    await stop(consumer, task)
    gaps = [b - a for a, b in itertools.pairwise(times)]
    # Lower bounds only (with timer slack): a loaded machine may always be later.
    assert gaps[0] >= 0.015
    assert gaps[1] >= 0.03
    assert gaps[2] >= 0.06


async def test_revoke_waits_for_the_batch_and_drops_the_other_fetched_records() -> None:
    client = StubClient()
    client.add(P0, b"a")
    client.add(P1, b"b")
    consumer = build(client)
    entered = asyncio.Event()
    release = asyncio.Event()
    handled: list[bytes] = []

    async def handler(batch: EventBatch) -> None:
        handled.extend(e.body for e in batch.events)
        if batch.partition_id == "0":
            entered.set()
            await release.wait()

    task = start(consumer, handler)
    await asyncio.wait_for(entered.wait(), 5)
    rebalance = asyncio.create_task(client.rebalance())
    await asyncio.sleep(0.05)
    assert not rebalance.done(), "the rebalance must wait for the in-flight batch"
    release.set()
    await asyncio.wait_for(rebalance, 5)
    await until(lambda: client.committed.get(P1) == 1)
    await stop(consumer, task)
    assert client.of("commit")[0] == (0, 1), "the in-flight batch is committed before the move"
    assert handled == [b"a", b"b"], "p1 is read again under the new assignment, handled once"


async def test_a_partition_no_longer_assigned_is_not_handled() -> None:
    client = StubClient()
    client.add(P0, b"a")
    client.add(P1, b"b")
    consumer = build(client)
    handled: list[str] = []

    async def handler(batch: EventBatch) -> None:
        handled.append(batch.partition_id)
        client.assigned.discard(P1)

    task = start(consumer, handler)
    await until(lambda: client.of("commit"))
    await asyncio.sleep(0.05)
    await stop(consumer, task)
    assert handled == ["0"]
    assert P1 not in client.committed


async def test_batch_outliving_the_drain_bound_is_not_committed() -> None:
    client = StubClient()
    client.add(P0, b"a")
    consumer = build(client, max_poll_interval_ms=30)
    entered = asyncio.Event()
    release = asyncio.Event()
    notified: list[EventBatch] = []

    async def handler(batch: EventBatch) -> None:
        entered.set()
        await release.wait()

    async def note(batch: EventBatch) -> None:
        notified.append(batch)

    task = start(consumer, handler, on_committed=note)
    await asyncio.wait_for(entered.wait(), 5)
    await asyncio.wait_for(client.rebalance(), 5)  # gives up waiting after 30 ms
    client.committed[P0] = 0
    assert not client.of("commit")
    consumer_closed = asyncio.create_task(consumer.close())
    release.set()
    await consumer_closed
    await asyncio.wait_for(task, 5)
    assert not client.of("commit")
    assert not notified


@pytest.mark.parametrize(
    "error",
    [
        kafka.CommitFailedError("broker-text"),
        kafka.IllegalStateError("broker-text"),
        kafka.RequestTimedOutError("broker-text"),
    ],
)
async def test_refused_commit_is_logged_and_run_carries_on(
    error: BaseException, caplog: pytest.LogCaptureFixture
) -> None:
    client = StubClient()
    client.add(P0, b"a")
    client.commit_errors = [error]
    consumer = build(client)
    handled: list[bytes] = []
    notified: list[bytes] = []

    async def handler(batch: EventBatch) -> None:
        handled.extend(e.body for e in batch.events)

    async def note(batch: EventBatch) -> None:
        notified.extend(e.body for e in batch.events)

    with caplog.at_level(logging.WARNING):
        task = start(consumer, handler, on_committed=note)
        await until(lambda: handled)
        client.add(P0, b"b")
        await until(lambda: notified)
        await stop(consumer, task)
    assert notified == [b"b"], "no notification for the batch whose commit was refused"
    assert "commit not accepted" in caplog.text
    assert "broker-text" not in caplog.text


async def test_unauthorized_commit_ends_run_with_forbidden() -> None:
    client = StubClient()
    client.add(P0, b"a")
    client.commit_errors = [kafka.GroupAuthorizationFailedError("broker-text")]
    consumer = build(client)
    with pytest.raises(ForbiddenError) as caught:
        await asyncio.wait_for(start(consumer, _ignore), 5)
    assert "broker-text" not in str(caught.value)
    assert client.stopped


async def test_transient_poll_error_is_retried() -> None:
    client = StubClient()
    client.add(P0, b"a")
    client.poll_errors = [kafka.KafkaConnectionError("broker-host")]
    consumer = build(client)
    task = start(consumer, _ignore)
    await until(lambda: client.committed.get(P0) == 1)
    await stop(consumer, task)


async def test_unauthorized_poll_ends_run_with_forbidden() -> None:
    client = StubClient()
    client.poll_errors = [kafka.TopicAuthorizationFailedError("broker-text")]
    consumer = build(client)
    with pytest.raises(ForbiddenError):
        await asyncio.wait_for(start(consumer, _ignore), 5)
    assert client.stopped


async def test_unreachable_broker_at_start_is_transient_and_stops_the_client() -> None:
    client = StubClient()
    client.start_error = kafka.KafkaConnectionError("broker-host")
    consumer = build(client)
    with pytest.raises(DependencyTransientError) as caught:
        await asyncio.wait_for(start(consumer, _ignore), 5)
    assert "broker-host" not in str(caught.value)
    assert client.stopped


async def test_close_interrupts_a_hanging_start() -> None:
    client = StubClient()
    client.hang_start = True
    consumer = build(client)
    task = start(consumer, _ignore)
    await until(lambda: client.of("subscribe"))
    await stop(consumer, task)
    assert client.stopped


async def test_close_lets_the_batch_finish_commits_it_and_returns() -> None:
    client = StubClient()
    client.add(P0, b"a")
    client.add(P1, b"b")
    consumer = build(client)
    entered = asyncio.Event()
    release = asyncio.Event()
    handled: list[bytes] = []

    async def handler(batch: EventBatch) -> None:
        entered.set()
        await release.wait()
        handled.extend(e.body for e in batch.events)

    task = start(consumer, handler)
    await asyncio.wait_for(entered.wait(), 5)
    await consumer.close()
    await consumer.close()  # idempotent
    await asyncio.sleep(0.02)
    assert not task.done()
    release.set()
    await asyncio.wait_for(task, 5)
    assert handled == [b"a"]
    assert client.committed == {P0: 1}, "nothing is committed that was not handled"
    assert client.stopped


async def test_close_before_run_and_run_after_close_build_no_client() -> None:
    client = StubClient()
    consumer = build(client)
    await consumer.close()
    await asyncio.wait_for(start(consumer, _ignore), 5)
    assert not client.of("built")


async def test_cancel_commits_nothing_and_leaves_the_group() -> None:
    client = StubClient()
    client.add(P0, b"a")
    consumer = build(client)
    entered = asyncio.Event()

    async def handler(batch: EventBatch) -> None:
        entered.set()
        await asyncio.Event().wait()

    task = start(consumer, handler)
    await asyncio.wait_for(entered.wait(), 5)
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task
    assert task.cancelled()
    assert not client.of("commit")
    assert client.stopped


async def test_second_concurrent_run_is_refused() -> None:
    client = StubClient()
    consumer = build(client)
    task = start(consumer, _ignore)
    await until(lambda: client.of("subscribe"))
    with pytest.raises(RuntimeError):
        await consumer.run(_ignore, max_batch_size=1, max_wait_seconds=0.01)
    await stop(consumer, task)


async def test_max_batch_size_must_be_positive() -> None:
    with pytest.raises(ValueError, match="max_batch_size"):
        await build(StubClient()).run(_ignore, max_batch_size=0, max_wait_seconds=1)


async def test_record_without_value_or_timestamp() -> None:
    client = StubClient()
    client.logs[P0].append(Record(0, None, timestamp=-1))
    consumer = build(client)
    seen: list[EventBatch] = []

    async def handler(batch: EventBatch) -> None:
        seen.append(batch)

    task = start(consumer, handler)
    await until(lambda: seen)
    await stop(consumer, task)
    assert seen[0].events[0].body == b""
    assert seen[0].events[0].enqueued_time is None


class RebalancingClient(StubClient):
    """The group rebalances while a poll is waiting, so its records carry the new epoch."""

    rebalance_in_poll = True

    async def getmany(
        self, *, timeout_ms: int, max_records: int
    ) -> dict[TopicPartition, list[Record]]:
        if self.rebalance_in_poll:
            self.rebalance_in_poll = False
            await self.rebalance()
        return await super().getmany(timeout_ms=timeout_ms, max_records=max_records)


async def test_a_failure_after_a_rebalance_during_a_poll_does_not_stall_the_partition() -> None:
    client = RebalancingClient()
    client.add(P0, b"a")
    consumer = build(client)
    attempts: list[int] = []

    async def handler(batch: EventBatch) -> None:
        attempts.append(len(batch.events))
        if len(attempts) == 1:
            raise ValueError("boom")

    task = start(consumer, handler)
    await until(lambda: client.committed.get(P0) == 1)
    await stop(consumer, task)
    assert len(attempts) == 2
    assert P0 not in client.paused_now


async def test_a_rebalance_forgets_the_backoff_of_the_old_assignment() -> None:
    client = StubClient()
    client.add(P0, b"a")
    consumer = build(client, backoff_base_seconds=0.2)
    attempts: list[int] = []

    async def handler(batch: EventBatch) -> None:
        attempts.append(len(batch.events))
        if len(attempts) == 1:
            raise ValueError("boom")

    task = start(consumer, handler)
    await until(lambda: client.of("pause"))
    await client.rebalance()
    await until(lambda: len(attempts) == 2)
    await asyncio.sleep(0.3)  # past the old backoff
    await stop(consumer, task)
    assert client.of("resume") == []


async def test_a_batch_that_fails_after_its_partition_was_revoked_is_not_rewound() -> None:
    client = StubClient()
    client.add(P0, b"a")
    consumer = build(client)
    rebalances: list[asyncio.Task[None]] = []

    async def handler(batch: EventBatch) -> None:
        if not rebalances:
            rebalances.append(asyncio.create_task(client.rebalance()))
            await asyncio.sleep(0.01)  # the revocation is now waiting for this batch
            raise ValueError("boom")

    task = start(consumer, handler)
    await until(lambda: client.committed.get(P0) == 1)
    await stop(consumer, task)
    assert client.of("seek") == []
    assert client.of("pause") == []
