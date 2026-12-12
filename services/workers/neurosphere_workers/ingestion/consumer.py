"""Ingestion consumer: drives the normalizer pipeline from an ``EventConsumer`` port.

Relation to the PRP-05 runtime. ``Worker``/``WorkerRunner`` is pull-based: the runner reads a
checkpoint from a ``CheckpointStore``, asks the worker to ``fetch_batch(checkpoint)`` and commits
after ``process_batch``. A push-based event stream owns partition load balancing, ownership and
its own checkpoint store, so squeezing it into ``fetch_batch`` would mean re-implementing
ownership and partition fan-out for no gain. This module therefore WRAPS rather than adapts: the
neutral ``EventConsumer`` port (PRP-88) commits a batch only after ``handle_batch`` returned
(checkpoint only after a durable accept or quarantine), and this module reuses the runtime's signal
handling, backoff and ``BatchOutcome``. ``runtime/`` is not modified.

If ``handle_batch`` raises, nothing is committed and the batch is redelivered from the last commit
(the pipeline tolerates redelivery by design). Whether the consumer's ``run`` also raises is the
consumer's business: Event Hubs keeps running and redelivers, the in-memory oracle raises.

The module imports no vendor SDK. ``on_event_batch`` keeps the Event-Hubs-shaped entry point (a
partition context with ``update_checkpoint`` and SDK events) for direct callers and delegates to
``handle_batch``; a raw SDK client passed as ``client`` is wrapped by ``as_event_consumer``.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any, Protocol

from neurosphere_core.errors import DependencyTransientError
from neurosphere_core.eventstream import ConsumedEvent, EventBatch, as_event_consumer

from neurosphere_workers.ingestion.models import BatchResult, RawMessage
from neurosphere_workers.ingestion.pipeline import PipelineDeps, process_batch
from neurosphere_workers.ingestion.settings import IngestionSettings
from neurosphere_workers.runtime import install_signal_handlers

logger = logging.getLogger("neurosphere.workers.ingestion")

_CLOSE_TIMEOUT_SECONDS = 30.0


class PartitionContextLike(Protocol):
    """The slice of an Event Hubs ``PartitionContext`` this module uses."""

    partition_id: str

    async def update_checkpoint(self, event: Any = None) -> None:
        """Persist the position of ``event`` (the blob checkpoint store)."""
        raise NotImplementedError


class EventLike(Protocol):
    """The slice of an Event Hubs ``EventData`` this module uses."""

    @property
    def body(self) -> Any: ...
    @property
    def offset(self) -> Any: ...
    @property
    def sequence_number(self) -> Any: ...
    @property
    def enqueued_time(self) -> datetime | None: ...


def to_raw_message(event: EventLike, partition_id: str) -> RawMessage:
    """Convert an SDK event; the body stays raw bytes (parsing is the pipeline's job)."""
    return RawMessage(
        body=b"".join(event.body),
        partition_id=partition_id,
        offset=str(event.offset),
        sequence_number=int(event.sequence_number),
        enqueued_time=event.enqueued_time or datetime.now(UTC),
    )


class IngestionConsumer:
    def __init__(
        self,
        client: Any,  # an EventConsumer, or a raw SDK client (coerced in ``run``)
        deps: PipelineDeps,
        settings: IngestionSettings,
    ) -> None:
        self._client = client
        self._deps = deps
        self._settings = settings
        self._shutdown = asyncio.Event()

    @property
    def draining(self) -> bool:
        return self._shutdown.is_set()

    def request_shutdown(self) -> None:
        if not self._shutdown.is_set():
            logger.info("shutdown requested", extra={"event": "ingestion.draining"})
            self._shutdown.set()

    async def handle_batch(self, batch: EventBatch) -> BatchResult | None:
        """Process one partition batch (the port handler). The caller commits after it returns."""
        if not batch.events:
            return None
        messages = [_raw_from_consumed(e, batch.partition_id) for e in batch.events]
        # Returns only when every message is accepted, a duplicate or quarantined (PRP-07 C4).
        return await process_batch(messages, self._deps, self._settings)

    async def on_event_batch(
        self, partition_context: PartitionContextLike, events: Sequence[EventLike]
    ) -> BatchResult | None:
        """Process one SDK-shaped batch, then checkpoint. Raises (no checkpoint) on failure."""
        if not events:
            return None
        batch = EventBatch(
            partition_id=partition_context.partition_id,
            events=tuple(_consumed_from_sdk(e) for e in events),
        )
        result = await self.handle_batch(batch)
        assert result is not None  # a non-empty batch always yields a result
        await partition_context.update_checkpoint(events[-1])
        _log_checkpointed(result)
        return result

    async def run(self, *, handle_signals: bool = True) -> int:
        """Consume until shutdown; return the process exit code (0 on a clean stop)."""
        consumer = as_event_consumer(self._client)
        uninstall = install_signal_handlers(self.request_shutdown) if handle_signals else None
        # Result of the batch in flight per partition, carried to its on_committed callback. A
        # partition has one batch in flight at a time and a redelivery overwrites the entry, so
        # the map never outgrows the partition count (a failed batch leaves nothing behind that
        # the redelivery does not replace).
        pending: dict[str, BatchResult] = {}

        async def _handler(batch: EventBatch) -> None:
            result = await self.handle_batch(batch)
            if result is not None:
                pending[batch.partition_id] = result

        async def _committed(batch: EventBatch) -> None:
            result = pending.pop(batch.partition_id, None)
            if result is not None:
                _log_checkpointed(result)

        receiver = asyncio.create_task(
            consumer.run(
                _handler,
                max_batch_size=self._settings.max_batch_size,
                max_wait_seconds=self._settings.max_wait_seconds,
                on_committed=_committed,
            )
        )
        stopper = asyncio.create_task(self._shutdown.wait())
        try:
            done, _ = await asyncio.wait({receiver, stopper}, return_when=asyncio.FIRST_COMPLETED)
            if receiver in done:
                receiver.result()  # surfaces a receiver crash
                return 1  # a consumer only ends on its own when closed unexpectedly
            await consumer.close()  # lets the receiver return after the in-flight batch
            # TimeoutError: a receiver can sit in its load-balancing sleep (up to 30 s) after
            # close(); a slow drain is still a clean stop (the ``finally`` cancels it).
            with contextlib.suppress(
                asyncio.CancelledError, DependencyTransientError, TimeoutError
            ):
                await asyncio.wait_for(receiver, timeout=_CLOSE_TIMEOUT_SECONDS)
            return 0
        finally:
            stopper.cancel()
            if not receiver.done():
                receiver.cancel()
            if uninstall is not None:
                uninstall()


def _log_checkpointed(result: BatchResult) -> None:
    """The per-batch log line; emitted only after the batch's position was committed."""
    logger.info(
        "batch checkpointed",
        extra={
            "event": "ingestion.batch_checkpointed",
            "outcome": result.outcome.value,
            "accepted": result.accepted,
            "duplicates": result.duplicates,
            "late": result.late,
            "quarantined": result.quarantined_total,
        },
    )


def _consumed_from_sdk(event: EventLike) -> ConsumedEvent:
    return ConsumedEvent(
        body=b"".join(event.body),
        offset=str(event.offset),
        sequence_number=int(event.sequence_number),
        enqueued_time=event.enqueued_time,
    )


def _raw_from_consumed(event: ConsumedEvent, partition_id: str) -> RawMessage:
    return RawMessage(
        body=event.body,
        partition_id=partition_id,
        offset=event.offset,
        sequence_number=event.sequence_number,
        enqueued_time=event.enqueued_time or datetime.now(UTC),
    )
