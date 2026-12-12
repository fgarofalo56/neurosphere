"""Neutral event-stream consumer port (PRP-88 item 2).

Vendor-neutral: no ``azure*`` imports. Adapters (Event Hubs, Kafka) implement ``EventConsumer``;
``InMemoryEventStream`` is the conformance oracle.

Delivery contract (the rule ``ingestion/consumer.py`` already follows):

* The consumer hands the handler one ``EventBatch`` at a time. Every batch holds events of a single
  partition, in partition order, at most ``max_batch_size`` long.
* The position is committed after the last event of a batch ONLY after the handler returned.
* A handler exception commits nothing and the batch is redelivered from the committed position,
  either by the same consumer (an SDK-style receiver releases the partition, re-claims it and keeps
  running) or by the next consumer of the same group. Whether ``run`` itself raises the error is
  implementation-defined; callers must not depend on either.
* Delivery is at-least-once; a given partition is read by one member of a consumer group at a time.
* ``run`` returns after ``close()``.
* A consumer is NOT re-runnable after ``close()`` (a real client is closed for good): build a new
  consumer to restart. A ``run`` that is cancelled releases what it holds.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol, runtime_checkable


@dataclass(frozen=True, slots=True)
class ConsumedEvent:
    """One event as read from a partition."""

    body: bytes
    offset: str
    sequence_number: int
    enqueued_time: datetime | None = None


@dataclass(frozen=True, slots=True)
class EventBatch:
    """Events of one partition, oldest first."""

    partition_id: str
    events: Sequence[ConsumedEvent]


BatchHandler = Callable[[EventBatch], Awaitable[None]]
BatchCommitted = Callable[[EventBatch], Awaitable[None]]


@runtime_checkable
class EventConsumer(Protocol):
    async def run(
        self,
        handler: BatchHandler,
        *,
        max_batch_size: int,
        max_wait_seconds: float,
        on_committed: BatchCommitted | None = None,
    ) -> None:
        """Deliver batches until ``close()``; a handler error commits nothing.

        ``on_committed`` (optional, async) is awaited with the same ``EventBatch`` the handler got,
        AFTER the batch's position was committed. It is never called for a batch whose handler or
        commit failed (that batch is redelivered, and the callback fires for the redelivery once it
        commits). It is a notification only: an exception it raises (``Exception``, not
        cancellation) is logged by the consumer and swallowed, so it neither redelivers a
        committed batch nor stops ``run``. It runs on the consumer's delivery path, so it should
        be quick; the next batch of that partition waits for it.
        """
        ...

    async def close(self) -> None:
        """Ask ``run`` to stop (the in-flight batch finishes first). Idempotent."""
        ...
