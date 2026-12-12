"""In-memory event stream: the conformance oracle for ``EventConsumer``.

Partitions are append-only lists. Each (consumer group, partition) has one committed position (the
index of the next event to read). A consumer holds a lease on a partition while it reads it, so one
group member reads a partition at a time; the lease is released when ``run`` exits for any reason
(close, handler error, cancellation).
"""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from datetime import UTC, datetime

from neurosphere_core.eventstream.notify import notify_committed
from neurosphere_core.eventstream.ports import (
    BatchCommitted,
    BatchHandler,
    ConsumedEvent,
    EventBatch,
)

_POLL_SECONDS = 0.005


class InMemoryEventStream:
    def __init__(self, partitions: Sequence[str] = ("0", "1")) -> None:
        if not partitions or len(set(partitions)) != len(partitions):
            raise ValueError("partitions must be a non-empty list of distinct ids")
        self._log: dict[str, list[ConsumedEvent]] = {p: [] for p in partitions}
        self._committed: dict[tuple[str, str], int] = {}
        self._leases: dict[tuple[str, str], object] = {}

    @property
    def partitions(self) -> tuple[str, ...]:
        return tuple(self._log)

    def publish(self, partition_id: str, body: bytes) -> ConsumedEvent:
        log = self._partition(partition_id)
        event = ConsumedEvent(
            body=body,
            offset=str(len(log)),
            sequence_number=len(log),
            enqueued_time=datetime.now(UTC),
        )
        log.append(event)
        return event

    def consumer(self, group: str) -> InMemoryEventConsumer:
        return InMemoryEventConsumer(self, group)

    def committed_offset(self, group: str, partition_id: str) -> str | None:
        """Offset of the last committed event, or None when nothing is committed."""
        self._partition(partition_id)
        position = self._committed.get((group, partition_id), 0)
        return str(position - 1) if position > 0 else None

    def _partition(self, partition_id: str) -> list[ConsumedEvent]:
        try:
            return self._log[partition_id]
        except KeyError:
            raise ValueError(f"unknown partition {partition_id!r}") from None

    def _read(self, group: str, partition_id: str, limit: int) -> list[ConsumedEvent]:
        start = self._committed.get((group, partition_id), 0)
        return self._log[partition_id][start : start + limit]

    def _commit(self, group: str, partition_id: str, event: ConsumedEvent) -> None:
        key = (group, partition_id)
        self._committed[key] = max(self._committed.get(key, 0), event.sequence_number + 1)

    def _acquire(self, group: str, partition_id: str, owner: object) -> bool:
        return self._leases.setdefault((group, partition_id), owner) is owner

    def _release(self, group: str, owner: object) -> None:
        for key in [k for k, v in self._leases.items() if k[0] == group and v is owner]:
            del self._leases[key]


class InMemoryEventConsumer:
    def __init__(self, stream: InMemoryEventStream, group: str) -> None:
        self._stream = stream
        self._group = group
        self._closed = asyncio.Event()

    async def run(
        self,
        handler: BatchHandler,
        *,
        max_batch_size: int,
        max_wait_seconds: float,
        on_committed: BatchCommitted | None = None,
    ) -> None:
        if max_batch_size < 1:
            raise ValueError("max_batch_size must be at least 1")
        idle = min(max(max_wait_seconds, 0.0), _POLL_SECONDS)
        try:
            while not self._closed.is_set():
                delivered = False
                for partition_id in self._stream.partitions:
                    if self._closed.is_set():
                        break
                    if not self._stream._acquire(self._group, partition_id, self):
                        continue
                    events = self._stream._read(self._group, partition_id, max_batch_size)
                    if events:
                        await self._process(handler, partition_id, events, on_committed)
                        delivered = True
                    await asyncio.sleep(0)  # yield between partitions, like a real receiver
                if not delivered:
                    await self._wait(idle)
        finally:
            self._stream._release(self._group, self)

    async def close(self) -> None:
        self._closed.set()

    async def _process(
        self,
        handler: BatchHandler,
        partition_id: str,
        events: list[ConsumedEvent],
        on_committed: BatchCommitted | None = None,
    ) -> None:
        """Handler first; commit only when it returned (an exception skips the commit)."""
        batch = EventBatch(partition_id=partition_id, events=tuple(events))
        await handler(batch)
        self._stream._commit(self._group, partition_id, events[-1])
        await notify_committed(on_committed, batch)

    async def _wait(self, seconds: float) -> None:
        try:
            await asyncio.wait_for(self._closed.wait(), timeout=seconds)
        except TimeoutError:
            return
