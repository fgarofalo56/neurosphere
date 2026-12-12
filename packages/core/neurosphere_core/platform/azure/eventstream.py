"""Event Hubs implementation of the neutral ``EventConsumer`` port (PRP-88 item 4).

Wraps an injected ``azure.eventhub.aio.EventHubConsumerClient``. ``receive_batch`` is push-based and
owns partition load balancing, ownership and its blob checkpoint store, so this adapter keeps that
machinery and adds the port's delivery contract on top:

* every non-empty SDK batch becomes one ``EventBatch`` (events of one partition, in order);
* ``update_checkpoint(events[-1])`` is called only after the handler returned, then
  ``on_committed`` (when given) is awaited; its errors are logged and swallowed;
* a handler exception checkpoints nothing and is re-raised into the SDK, which behaves exactly as
  it always has: it releases the partition, re-claims it on the next load-balancing pass and
  redelivers from the last checkpoint, while ``receive_batch`` (and so ``run``) keeps running;
  a transient pipeline error is therefore never a process crash;
* ``run`` ends only after ``close()`` or when ``receive_batch`` ends on its own (a crash is raised);
* ``close()`` closes the client, then drains ``receive_batch`` for up to 30 s (it can sit in its
  load-balancing sleep after close); a slow drain is still a clean stop.

A consumer is not re-runnable after ``close()``: build a new one (and a new client).
"""

from __future__ import annotations

import asyncio
import contextlib
from datetime import UTC, datetime
from typing import Final

from azure.eventhub import EventData
from azure.eventhub.aio import EventHubConsumerClient, PartitionContext

from neurosphere_core.errors import DependencyTransientError
from neurosphere_core.eventstream import (
    BatchCommitted,
    BatchHandler,
    ConsumedEvent,
    EventBatch,
    notify_committed,
)

__all__ = ["EventHubsEventConsumer", "to_consumed_event"]

CLOSE_TIMEOUT_SECONDS: Final = 30.0


def to_consumed_event(event: EventData) -> ConsumedEvent:
    """Convert an SDK event; the body stays raw bytes (SDK bodies are iterables of chunks)."""
    return ConsumedEvent(
        body=b"".join(event.body),  # type: ignore[arg-type]
        offset=str(event.offset),
        sequence_number=int(event.sequence_number or 0),
        enqueued_time=event.enqueued_time or datetime.now(UTC),
    )


class EventHubsEventConsumer:
    def __init__(
        self,
        client: EventHubConsumerClient,
        *,
        close_timeout_seconds: float = CLOSE_TIMEOUT_SECONDS,
    ) -> None:
        self._client = client
        self._close_timeout = close_timeout_seconds
        self._receiver: asyncio.Task[None] | None = None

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

        async def _callback(partition_context: PartitionContext, events: list[EventData]) -> None:
            if not events:
                return
            batch = EventBatch(
                partition_id=partition_context.partition_id,
                events=tuple(to_consumed_event(e) for e in events),
            )
            await handler(batch)  # an exception goes to the SDK: no checkpoint, redelivery
            # Only reached when the handler returned.
            await partition_context.update_checkpoint(events[-1])
            # Committed: a callback error is logged, never raised into the SDK (no redelivery).
            await notify_committed(on_committed, batch)

        receiver = asyncio.create_task(
            self._client.receive_batch(
                on_event_batch=_callback,
                max_batch_size=max_batch_size,
                max_wait_time=max_wait_seconds,
                starting_position="-1",
            )
        )
        self._receiver = receiver
        try:
            await asyncio.wait({receiver})
            if not receiver.cancelled():
                receiver.result()  # surfaces a receiver crash
        finally:
            if not receiver.done():
                await self._abort(receiver)

    async def close(self) -> None:
        await self._client.close()  # lets receive_batch return after the in-flight batch
        receiver = self._receiver
        if receiver is not None and not receiver.done():
            with contextlib.suppress(
                asyncio.CancelledError, DependencyTransientError, TimeoutError
            ):
                await asyncio.wait_for(receiver, timeout=self._close_timeout)

    async def _abort(self, receiver: asyncio.Task[None]) -> None:
        """Cancellation path of ``run``: release ownership, then stop the receiver."""
        # A hung handler would hold close() forever: bound it like the drain, then cancel.
        with contextlib.suppress(TimeoutError, asyncio.CancelledError):
            await asyncio.wait_for(self._client.close(), timeout=self._close_timeout)
        receiver.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await receiver
