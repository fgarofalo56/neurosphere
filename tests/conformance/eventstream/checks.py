"""Shared conformance checks for the ``EventConsumer`` port (PRP-88 item 2).

Each check takes a fresh ``StreamHarness`` and raises ``AssertionError`` on a violation. The harness
is deliberately small so it can sit over a real broker (Event Hubs emulator, Kafka) as well as the
in-memory oracle, with no peeking into internals: positions are observed only through what a later
consumer of the same group receives.

Harness contract:
* ``partitions``: at least two partition ids that exist and are empty.
* ``publish``: append bodies to one partition, in order.
* ``new_consumer(group)``: a fresh consumer for the group. A "restart" is: stop the old consumer
  (``close`` or cancel its ``run`` task), then ``new_consumer`` for the same group.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Awaitable, Callable, Sequence
from typing import Protocol

from neurosphere_core.eventstream import EventBatch, EventConsumer

TIMEOUT = 10.0
MAX_BATCH = 3
MAX_WAIT = 0.05


class StreamHarness(Protocol):
    @property
    def partitions(self) -> Sequence[str]: ...

    async def publish(self, partition_id: str, bodies: Sequence[bytes]) -> None: ...

    def new_consumer(self, group: str) -> EventConsumer: ...


Check = Callable[[StreamHarness], Awaitable[None]]


class _FailureError(Exception):
    """Marker raised by a check's own handler to simulate a handler error."""


class _Collector:
    """A handler that records batches and signals when enough events arrived."""

    def __init__(self, expected: int) -> None:
        self.batches: list[EventBatch] = []
        self.expected = expected
        self.done = asyncio.Event()

    @property
    def bodies(self) -> list[bytes]:
        return [e.body for b in self.batches for e in b.events]

    async def __call__(self, batch: EventBatch) -> None:
        self.batches.append(batch)
        if len(self.bodies) >= self.expected:
            self.done.set()


async def _drain(consumer: EventConsumer, collector: _Collector) -> None:
    """Run ``consumer`` until the collector has what it expects, then close and join."""
    task = asyncio.create_task(
        consumer.run(collector, max_batch_size=MAX_BATCH, max_wait_seconds=MAX_WAIT)
    )
    try:
        try:
            await asyncio.wait_for(collector.done.wait(), TIMEOUT)
        except TimeoutError:
            raise AssertionError(
                f"expected {collector.expected} events, got {len(collector.bodies)}"
            ) from None
        await asyncio.sleep(0.1)  # let any surplus (redelivery) show up before we stop
    finally:
        await consumer.close()
        await asyncio.wait_for(task, TIMEOUT)


def _bodies(prefix: str, count: int) -> list[bytes]:
    return [f"{prefix}-{i:03d}".encode() for i in range(count)]


async def check_delivers_in_order_per_partition(h: StreamHarness) -> None:
    first, second = h.partitions[0], h.partitions[1]
    await h.publish(first, _bodies("a", 10))
    await h.publish(second, _bodies("b", 10))
    collector = _Collector(20)
    await _drain(h.new_consumer("order"), collector)
    for pid, prefix in ((first, "a"), (second, "b")):
        got = [e for b in collector.batches if b.partition_id == pid for e in b.events]
        assert [e.body for e in got] == _bodies(prefix, 10), f"partition {pid} out of order"
        seqs = [e.sequence_number for e in got]
        assert seqs == sorted(seqs), "sequence numbers must increase within a partition"
    for batch in collector.batches:
        assert 0 < len(batch.events) <= MAX_BATCH, "batch exceeds max_batch_size"


async def check_commit_only_after_handler_returns(h: StreamHarness) -> None:
    """A consumer that dies mid-handler has committed nothing: the batch is delivered again."""
    pid = h.partitions[0]
    await h.publish(pid, _bodies("c", 2))
    entered = asyncio.Event()

    async def hangs(batch: EventBatch) -> None:
        entered.set()
        await asyncio.Event().wait()

    task = asyncio.create_task(
        h.new_consumer("crash").run(hangs, max_batch_size=MAX_BATCH, max_wait_seconds=MAX_WAIT)
    )
    await asyncio.wait_for(entered.wait(), TIMEOUT)
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task
    collector = _Collector(2)
    await _drain(h.new_consumer("crash"), collector)
    assert collector.bodies == _bodies("c", 2), "events were committed before the handler returned"


async def _raise_failure() -> None:
    raise _FailureError


async def check_redelivery_on_handler_error(h: StreamHarness) -> None:
    """A handler error propagates out of run, commits nothing and the batch is redelivered."""
    pid = h.partitions[0]
    await h.publish(pid, _bodies("e", 2))

    async def fails(batch: EventBatch) -> None:
        await _raise_failure()

    consumer = h.new_consumer("errors")
    raised = False
    try:
        await asyncio.wait_for(
            consumer.run(fails, max_batch_size=MAX_BATCH, max_wait_seconds=MAX_WAIT), TIMEOUT
        )
    except _FailureError:
        raised = True
    finally:
        await consumer.close()
    assert raised, "a handler exception must propagate out of run"
    collector = _Collector(2)
    await _drain(h.new_consumer("errors"), collector)
    assert collector.bodies == _bodies("e", 2), "a failed batch must be redelivered"


async def check_restart_resumes_from_committed_position(h: StreamHarness) -> None:
    pid = h.partitions[0]
    await h.publish(pid, _bodies("r", 5))
    await _drain(h.new_consumer("resume"), _Collector(5))
    await h.publish(pid, _bodies("s", 3))
    collector = _Collector(3)
    await _drain(h.new_consumer("resume"), collector)
    assert collector.bodies == _bodies("s", 3), "restart must resume after the committed events"


async def check_groups_are_independent(h: StreamHarness) -> None:
    pid = h.partitions[0]
    await h.publish(pid, _bodies("g", 4))
    for group in ("group-one", "group-two"):
        collector = _Collector(4)
        await _drain(h.new_consumer(group), collector)
        assert collector.bodies == _bodies("g", 4), f"group {group} must see every event"


async def check_one_group_member_per_partition(h: StreamHarness) -> None:
    """Two members of one group: every event handled once and no partition read by both."""
    first, second = h.partitions[0], h.partitions[1]
    await h.publish(first, _bodies("m", 8))
    await h.publish(second, _bodies("n", 8))
    seen: list[tuple[str, str, bytes]] = []
    done = asyncio.Event()

    def handler_for(member: str) -> Callable[[EventBatch], Awaitable[None]]:
        async def handle(batch: EventBatch) -> None:
            seen.extend((member, batch.partition_id, e.body) for e in batch.events)
            if len(seen) >= 16:
                done.set()

        return handle

    members = {"one": h.new_consumer("shared"), "two": h.new_consumer("shared")}
    tasks = [
        asyncio.create_task(
            c.run(handler_for(name), max_batch_size=MAX_BATCH, max_wait_seconds=MAX_WAIT)
        )
        for name, c in members.items()
    ]
    try:
        await asyncio.wait_for(done.wait(), TIMEOUT)
        await asyncio.sleep(0.1)
    finally:
        for c in members.values():
            await c.close()
        await asyncio.wait_for(asyncio.gather(*tasks), TIMEOUT)
    bodies = [b for _, _, b in seen]
    assert sorted(bodies) == sorted(_bodies("m", 8) + _bodies("n", 8)), "events lost or duplicated"
    readers: dict[str, set[str]] = {}
    for member, pid, _ in seen:
        readers.setdefault(pid, set()).add(member)
    assert all(len(v) == 1 for v in readers.values()), (
        f"a partition was read by two members: {readers}"
    )


CHECKS: dict[str, Check] = {
    "delivers_in_order_per_partition": check_delivers_in_order_per_partition,
    "commit_only_after_handler_returns": check_commit_only_after_handler_returns,
    "redelivery_on_handler_error": check_redelivery_on_handler_error,
    "restart_resumes_from_committed_position": check_restart_resumes_from_committed_position,
    "groups_are_independent": check_groups_are_independent,
    "one_group_member_per_partition": check_one_group_member_per_partition,
}
