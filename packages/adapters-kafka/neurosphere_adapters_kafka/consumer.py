"""Kafka implementation of the neutral ``EventConsumer`` port.

One batch is the records of one partition from one poll. The handler is awaited, then
``last_offset + 1`` is committed (auto-commit is off), then ``on_committed``.

``getmany`` moves the in-memory position, so a batch whose handler failed is sought back to and its
partition paused for a short backoff; the other partitions keep flowing.

Rebalances: the group is rebalanced by a background task while a handler runs. The revoke callback
waits for the in-flight batch (handler and commit) so the next owner cannot start on that partition
early, and raises an epoch that makes records fetched before it unusable. The new assignment starts
from the committed offsets, so those records are delivered again.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Coroutine
from datetime import UTC, datetime
from typing import Any, Final

from aiokafka import AIOKafkaConsumer, TopicPartition
from aiokafka import errors as kafka
from aiokafka.abc import AbstractTokenProvider, ConsumerRebalanceListener
from neurosphere_core.eventstream import (
    BatchCommitted,
    BatchHandler,
    ConsumedEvent,
    EventBatch,
    notify_committed,
)

from neurosphere_adapters_kafka.connection import (
    connection_options,
    quiet_client_logs,
    stop_quietly,
)
from neurosphere_adapters_kafka.errors import is_retriable, translating_kafka
from neurosphere_adapters_kafka.settings import DEFAULT_GROUP_ID, KafkaSettings

__all__ = ["MAX_POLL_INTERVAL_MS", "KafkaEventConsumer"]

logger = logging.getLogger("neurosphere.adapters.kafka")

#: Longest a batch may take before the member is put out of the group. The ingestion pipeline has
#: no batch deadline; its worst ordinary case is 100 messages (``max_batch_size``), each with two
#: sink writes of 3 tries whose backoff sleeps reach 1.5 s per write: 300 s of sleeping. 900 s
#: leaves another 6 s per message for the calls themselves. A crashed member is still detected by
#: the much shorter session timeout; this bounds only a live member with a stuck handler.
MAX_POLL_INTERVAL_MS: Final = 900_000
SESSION_TIMEOUT_MS: Final = 30_000
HEARTBEAT_INTERVAL_MS: Final = 3_000
#: Delay before a failed partition is read again; doubles per failure up to the maximum.
BACKOFF_BASE_SECONDS: Final = 0.05
BACKOFF_MAX_SECONDS: Final = 5.0
COMMIT_TIMEOUT_SECONDS: Final = 30.0
CLOSE_TIMEOUT_SECONDS: Final = 30.0
_MIN_WAIT_SECONDS: Final = 0.01


def _to_event(record: Any) -> ConsumedEvent:
    stamp = record.timestamp
    return ConsumedEvent(
        body=record.value or b"",
        offset=str(record.offset),
        sequence_number=int(record.offset),
        enqueued_time=None if stamp < 0 else datetime.fromtimestamp(stamp / 1000, UTC),
    )


class _Run:
    """State of one ``run``: the client and the partitions in backoff."""

    def __init__(self, client: Any) -> None:
        self.client = client
        self.resume_at: dict[TopicPartition, float] = {}
        self.failures: dict[TopicPartition, int] = {}
        self.epoch = 0


class _Listener(ConsumerRebalanceListener):
    def __init__(self, owner: KafkaEventConsumer) -> None:
        self._owner = owner

    async def on_partitions_revoked(  # pyright: ignore[reportIncompatibleMethodOverride]
        self, revoked: Any
    ) -> None:
        await self._owner._revoked()

    def on_partitions_assigned(self, assigned: Any) -> None:
        return None


class KafkaEventConsumer:
    def __init__(
        self,
        settings: KafkaSettings,
        *,
        group_id: str | None = None,
        token_provider: AbstractTokenProvider | None = None,
        consumer_factory: Callable[..., Any] = AIOKafkaConsumer,
        session_timeout_ms: int = SESSION_TIMEOUT_MS,
        heartbeat_interval_ms: int = HEARTBEAT_INTERVAL_MS,
        max_poll_interval_ms: int = MAX_POLL_INTERVAL_MS,
        backoff_base_seconds: float = BACKOFF_BASE_SECONDS,
        backoff_max_seconds: float = BACKOFF_MAX_SECONDS,
    ) -> None:
        self._topic = settings.topic
        self._group_id = group_id or settings.group_id or DEFAULT_GROUP_ID
        self._options: dict[str, Any] = {
            **connection_options(settings, token_provider),
            "group_id": self._group_id,
            "enable_auto_commit": False,
            "auto_offset_reset": "earliest",
            "session_timeout_ms": session_timeout_ms,
            "heartbeat_interval_ms": heartbeat_interval_ms,
            "max_poll_interval_ms": max_poll_interval_ms,
            # How long a rebalance waits for a member to rejoin: as long as a batch may take.
            "rebalance_timeout_ms": max_poll_interval_ms,
        }
        self._factory = consumer_factory
        self._drain_timeout = max_poll_interval_ms / 1000
        self._backoff_base = backoff_base_seconds
        self._backoff_max = backoff_max_seconds
        self._closed = asyncio.Event()
        self._handling = asyncio.Lock()
        self._running = False
        self._epoch = 0  # raised by every revocation
        self._abandoned = -1  # batches fetched at or before this epoch must not commit

    async def close(self) -> None:
        """Ask ``run`` to stop; the in-flight batch finishes and is committed first."""
        self._closed.set()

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
        if self._closed.is_set():
            return
        if self._running:
            raise RuntimeError("this consumer is already running")
        self._running = True
        client: Any = None
        try:
            with translating_kafka():
                quiet_client_logs()
                client = self._factory(**self._options)
                client.subscribe([self._topic], listener=_Listener(self))
                started, _ = await self._unless_closed(client.start())
            if not started:
                return
            state = _Run(client)
            state.epoch = self._epoch
            wait = max(max_wait_seconds, _MIN_WAIT_SECONDS)
            while not self._closed.is_set():
                polled = await self._poll(state, wait, max_batch_size)
                if polled is None:
                    continue
                records, epoch = polled
                for partition, fetched in records.items():
                    if fetched:
                        await self._deliver(state, partition, fetched, epoch, handler, on_committed)
        finally:
            self._running = False
            if client is not None:
                await stop_quietly(client, CLOSE_TIMEOUT_SECONDS)  # leaves the group

    async def _unless_closed(self, work: Coroutine[Any, Any, Any]) -> tuple[bool, Any]:
        """``(True, result)``, or ``(False, None)`` when ``close()`` interrupted ``work``."""
        task = asyncio.create_task(work)
        closed = asyncio.create_task(self._closed.wait())
        try:
            await asyncio.wait({task, closed}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            closed.cancel()
            if not task.done():
                task.cancel()
            await asyncio.wait({task, closed})
        if task.cancelled():
            return False, None
        return True, task.result()

    async def _poll(
        self, state: _Run, wait: float, limit: int
    ) -> tuple[dict[TopicPartition, list[Any]], int] | None:
        now = asyncio.get_running_loop().time()
        self._sync(state)
        for partition, due in list(state.resume_at.items()):
            if due <= now:
                del state.resume_at[partition]
                if partition in state.client.assignment():
                    state.client.resume(partition)
            else:
                wait = min(wait, max(due - now, _MIN_WAIT_SECONDS))

        async def fetch() -> tuple[dict[TopicPartition, list[Any]], int]:
            records = await state.client.getmany(timeout_ms=int(wait * 1000), max_records=limit)
            # Read with no await after the drain: a later revocation makes these records stale.
            return records, self._epoch

        try:
            done, result = await self._unless_closed(fetch())
        except kafka.KafkaError as exc:
            if not is_retriable(exc):
                with translating_kafka():
                    raise
            self._log("kafka.poll_failed", "poll failed; retrying", error_type=type(exc).__name__)
            await self._unless_closed(asyncio.sleep(max(self._backoff_base, wait)))
            return None
        return result if done else None

    async def _deliver(
        self,
        state: _Run,
        partition: TopicPartition,
        records: list[Any],
        epoch: int,
        handler: BatchHandler,
        on_committed: BatchCommitted | None,
    ) -> None:
        batch = EventBatch(
            partition_id=str(partition.partition),
            events=tuple(_to_event(record) for record in records),
        )
        async with self._handling:
            if self._closed.is_set() or not self._owns(state, partition, epoch):
                return  # not handled, so not committed: the next owner reads them again
            try:
                await handler(batch)
            except Exception as exc:
                # Type only: a handler's message may quote the payload.
                self._log(
                    "kafka.handler_failed",
                    "batch handler failed; the batch will be redelivered",
                    partition_id=batch.partition_id,
                    events=len(records),
                    error_type=type(exc).__name__,
                )
                if self._owns(state, partition, epoch):
                    self._rewind(state, partition, records[0].offset)
                return
            state.failures.pop(partition, None)
            committed = epoch > self._abandoned and await self._commit(
                state, partition, records[-1].offset + 1
            )
        if committed:
            await notify_committed(on_committed, batch)

    def _owns(self, state: _Run, partition: TopicPartition, epoch: int) -> bool:
        return epoch == self._epoch and partition in state.client.assignment()

    def _sync(self, state: _Run) -> None:
        """Forget the backoffs of an earlier assignment: a new one starts unpaused.

        Called before the backoff state is read or written. A rebalance during a poll hands out
        records of the new epoch, and a pause recorded for them under the old one would be
        forgotten by the next poll, leaving the partition paused for good.
        """
        if state.epoch != self._epoch:
            state.epoch = self._epoch
            state.resume_at.clear()
            state.failures.clear()

    def _rewind(self, state: _Run, partition: TopicPartition, offset: int) -> None:
        self._sync(state)
        failures = state.failures.get(partition, 0) + 1
        state.failures[partition] = failures
        delay = min(self._backoff_max, self._backoff_base * 2 ** min(failures - 1, 20))
        state.client.seek(partition, offset)
        state.client.pause(partition)
        state.resume_at[partition] = asyncio.get_running_loop().time() + delay

    async def _commit(self, state: _Run, partition: TopicPartition, offset: int) -> bool:
        """Commit ``offset`` (the next one to read); False when it did not happen."""
        try:
            async with asyncio.timeout(COMMIT_TIMEOUT_SECONDS):
                await state.client.commit({partition: offset})
        except (kafka.CommitFailedError, kafka.IllegalStateError, TimeoutError) as exc:
            reason = type(exc).__name__
        except kafka.KafkaError as exc:
            if not is_retriable(exc):
                with translating_kafka():
                    raise
            reason = type(exc).__name__
        else:
            return True
        self._log(
            "kafka.commit_skipped",
            "commit not accepted; a later commit of the partition covers the batch, "
            "or its next owner reads it again",
            partition_id=str(partition.partition),
            error_type=reason,
        )
        return False

    async def _revoked(self) -> None:
        held = self._epoch
        self._epoch += 1
        try:
            async with asyncio.timeout(self._drain_timeout):
                async with self._handling:
                    pass
        except TimeoutError:
            # The group has given up on us: a late commit could rewind the next owner's.
            self._abandoned = held
            self._log("kafka.revoke_timeout", "a batch outlived its partition assignment")

    def _log(self, event: str, message: str, **counts: Any) -> None:
        logger.warning(message, extra={"event": event, **counts})
