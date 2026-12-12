"""PRP-88 item 4: the shared EventConsumer checks run against ``EventHubsEventConsumer``.

The SDK is replaced by an in-process fake of the slice the adapter uses, built to behave like the
real ``EventHubConsumerClient.receive_batch``:

* a callback loop per OWNED partition; ownership is per consumer group and balanced across the
  group's running clients (a client claims at most ceil(partitions / members) and gives surplus
  partitions back between batches);
* the callback is invoked with an EMPTY list when ``max_wait_time`` passes without events;
* an exception raised by the callback is NOT propagated out of ``receive_batch``: the SDK's
  partition task ends, its ``finally`` closes the consumer and releases ownership, and the next
  load-balancing pass re-claims the partition and resumes from the last checkpoint (redelivery)
  while ``receive_batch`` keeps running;
* ``update_checkpoint(event)`` stores the position of that event per (group, partition);
* ``close()`` stops the client after its in-flight batch and ``receive_batch`` then returns;
  cancelling ``receive_batch`` releases ownership too. (A real broker may keep ownership until it
  expires, about 30 s; the emulator suite covers that.)
"""

from __future__ import annotations

import asyncio
import contextlib
import importlib.util
import math
import sys
from collections.abc import Awaitable, Callable, Iterator, Sequence
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType
from typing import Any, cast

import pytest
from neurosphere_core.eventstream import EventConsumer
from neurosphere_core.platform.azure.eventstream import EventHubsEventConsumer

_CHECKS = Path(__file__).resolve().with_name("checks.py")


def _load_checks() -> ModuleType:
    name = "conformance_eventstream_checks_eventhubs_fake"
    spec = importlib.util.spec_from_file_location(name, _CHECKS)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


checks: Any = _load_checks()

_BALANCE_SECONDS = 0.01


class FakeEventData:
    def __init__(self, body: bytes, sequence_number: int) -> None:
        self._chunks = [body[:2], body[2:]]
        self.offset = str(sequence_number)
        self.sequence_number = sequence_number
        self.enqueued_time: datetime | None = datetime.now(UTC)

    @property
    def body(self) -> Iterator[bytes]:  # SDK bodies are iterables of byte chunks
        return iter(self._chunks)


class FakeHub:
    def __init__(self, partitions: Sequence[str]) -> None:
        self.partitions = tuple(partitions)
        self.log: dict[str, list[FakeEventData]] = {p: [] for p in partitions}
        self.checkpoints: dict[tuple[str, str], int] = {}
        self.owners: dict[tuple[str, str], object] = {}
        self.running: dict[str, set[object]] = {}

    def publish(self, partition_id: str, body: bytes) -> None:
        log = self.log[partition_id]
        log.append(FakeEventData(body, len(log)))


class FakePartitionContext:
    def __init__(self, hub: FakeHub, group: str, partition_id: str) -> None:
        self._hub = hub
        self._group = group
        self.partition_id = partition_id

    async def update_checkpoint(self, event: FakeEventData) -> None:
        key = (self._group, self.partition_id)
        self._hub.checkpoints[key] = max(self._hub.checkpoints.get(key, -1), event.sequence_number)


Callback = Callable[[FakePartitionContext, list[FakeEventData]], Awaitable[None]]


class FakeConsumerClient:
    """The slice of ``EventHubConsumerClient`` the adapter uses: ``receive_batch`` and ``close``."""

    def __init__(self, hub: FakeHub, group: str) -> None:
        self._hub = hub
        self._group = group
        self._closed = asyncio.Event()
        self._stopped = asyncio.Event()
        self._started = False
        self._release: set[str] = set()
        self._readers: dict[str, asyncio.Task[None]] = {}

    async def receive_batch(
        self,
        on_event_batch: Callback,
        *,
        max_batch_size: int,
        max_wait_time: float,
        starting_position: str,
    ) -> None:
        assert starting_position == "-1", "the adapter reads from the start of each partition"
        if self._closed.is_set():
            return
        self._started = True
        members = self._hub.running.setdefault(self._group, set())
        members.add(self)
        try:
            while not self._closed.is_set():
                self._balance(on_event_batch, max_batch_size, max_wait_time)
                await asyncio.sleep(_BALANCE_SECONDS)
            await asyncio.gather(*self._readers.values(), return_exceptions=True)
        finally:
            members.discard(self)
            for task in self._readers.values():
                task.cancel()
            for pid in self._hub.partitions:
                if self._hub.owners.get((self._group, pid)) is self:
                    del self._hub.owners[(self._group, pid)]
            self._stopped.set()

    async def close(self) -> None:
        self._closed.set()
        if self._started:
            await self._stopped.wait()

    def _balance(self, callback: Callback, max_batch_size: int, max_wait_time: float) -> None:
        hub = self._hub
        quota = math.ceil(len(hub.partitions) / max(len(hub.running[self._group]), 1))
        owned = [p for p in hub.partitions if hub.owners.get((self._group, p)) is self]
        for pid in owned[quota:]:
            self._release.add(pid)  # give surplus back once its in-flight batch is done
        for pid in hub.partitions:
            key = (self._group, pid)
            if len(owned) >= quota or key in hub.owners:
                continue
            hub.owners[key] = self
            owned.append(pid)
            self._readers[pid] = asyncio.create_task(
                self._read(pid, callback, max_batch_size, max_wait_time)
            )

    async def _read(
        self, pid: str, callback: Callback, max_batch_size: int, max_wait_time: float
    ) -> None:
        hub = self._hub
        key = (self._group, pid)
        context = FakePartitionContext(hub, self._group, pid)
        position = hub.checkpoints.get(key, -1) + 1
        try:
            while not self._closed.is_set() and pid not in self._release:
                events = hub.log[pid][position : position + max_batch_size]
                if not events:
                    await asyncio.sleep(max_wait_time)
                    with contextlib.suppress(Exception):
                        await callback(context, [])  # max_wait_time elapsed: empty batch
                    continue
                try:
                    await callback(context, events)
                except Exception:
                    # SDK: the partition task ends; ``finally`` releases ownership and the next
                    # balancing pass re-claims it, resuming from the last checkpoint.
                    return
                position += len(events)
                await asyncio.sleep(0)
        finally:
            self._release.discard(pid)
            if hub.owners.get(key) is self:
                del hub.owners[key]


class FakeHubsHarness:
    timeout_seconds = 10.0

    def __init__(self) -> None:
        self.hub = FakeHub(("0", "1"))

    @property
    def partitions(self) -> Sequence[str]:
        return self.hub.partitions

    async def publish(self, partition_id: str, bodies: Sequence[bytes]) -> None:
        for body in bodies:
            self.hub.publish(partition_id, body)

    def new_consumer(self, group: str) -> EventConsumer:
        client = FakeConsumerClient(self.hub, group)
        return EventHubsEventConsumer(cast(Any, client), close_timeout_seconds=0.3)


@pytest.mark.parametrize("name", sorted(checks.CHECKS))
async def test_eventhubs_adapter_passes_over_the_fake_sdk(name: str) -> None:
    await checks.CHECKS[name](FakeHubsHarness())


async def test_adapter_checkpoints_the_last_event_only_after_the_handler() -> None:
    harness = FakeHubsHarness()
    await harness.publish("0", [b"abcd-1", b"abcd-2"])
    seen_at_handler: list[int] = []

    async def handler(batch: Any) -> None:
        seen_at_handler.append(harness.hub.checkpoints.get(("g", "0"), -1))
        assert [e.body for e in batch.events] == [b"abcd-1", b"abcd-2"]

    consumer = harness.new_consumer("g")
    task = asyncio.create_task(consumer.run(handler, max_batch_size=5, max_wait_seconds=0.05))
    for _ in range(200):
        if harness.hub.checkpoints.get(("g", "0")) == 1:
            break
        await asyncio.sleep(0.01)
    await consumer.close()
    await asyncio.wait_for(task, 5)
    assert seen_at_handler == [-1]  # nothing was checkpointed while the handler ran
    assert harness.hub.checkpoints[("g", "0")] == 1  # then the LAST event was


async def test_adapter_rejects_a_zero_batch_size() -> None:
    consumer = FakeHubsHarness().new_consumer("g")

    async def handler(batch: Any) -> None:
        return None

    with pytest.raises(ValueError, match="max_batch_size"):
        await consumer.run(handler, max_batch_size=0, max_wait_seconds=0.05)


async def test_adapter_keeps_running_after_a_handler_error_and_redelivers_from_the_checkpoint() -> (
    None
):
    harness = FakeHubsHarness()
    await harness.publish("0", [b"abcd-1", b"abcd-2"])
    attempts: list[int] = []

    async def handler(batch: Any) -> None:
        attempts.append(harness.hub.checkpoints.get(("g", "0"), -1))
        if len(attempts) == 1:
            raise RuntimeError("transient pipeline error")

    consumer = harness.new_consumer("g")
    task = asyncio.create_task(consumer.run(handler, max_batch_size=5, max_wait_seconds=0.05))
    for _ in range(300):
        if harness.hub.checkpoints.get(("g", "0")) == 1:
            break
        await asyncio.sleep(0.01)
    assert not task.done(), "a handler error must not end run (the SDK redelivers)"
    assert attempts == [-1, -1]  # redelivered from the same (absent) checkpoint
    assert harness.hub.checkpoints[("g", "0")] == 1
    await consumer.close()
    await asyncio.wait_for(task, 5)
