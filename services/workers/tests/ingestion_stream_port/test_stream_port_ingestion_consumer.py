"""PRP-88 item 4: the ingestion consumer's commit / quarantine / shutdown rules, through the port.

The same rules ``ingestion/test_consumer_checkpoint.py`` proves with an Event Hubs partition
context, here driven through the neutral ``EventConsumer`` port (in-memory stream or a scripted
consumer): no SDK object appears anywhere.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime
from typing import Any

import pytest
from neurosphere_core.errors import DependencyTransientError
from neurosphere_core.eventstream import (
    BatchCommitted,
    BatchHandler,
    ConsumedEvent,
    EventBatch,
    EventConsumer,
    InMemoryEventStream,
    as_event_consumer,
)
from neurosphere_workers.ingestion.consumer import IngestionConsumer
from neurosphere_workers.ingestion.fakes import (
    FakeArchiveSink,
    FakeLedgerSink,
    FakeMarkerStore,
    FakeQuarantineSink,
    FakeWatermarkStore,
)
from neurosphere_workers.ingestion.models import BatchResult
from neurosphere_workers.ingestion.pipeline import PipelineDeps
from neurosphere_workers.ingestion.settings import IngestionSettings

_T0 = datetime(2026, 10, 1, 12, 0, 0, tzinfo=UTC)
_GARBAGE = b"garbage-bytes"  # not a hub message: the pipeline quarantines it


class _Sinks:
    def __init__(self) -> None:
        self.quarantine = FakeQuarantineSink()
        self.archive = FakeArchiveSink()
        self.ledger = FakeLedgerSink()
        self.markers = FakeMarkerStore()
        self.watermarks = FakeWatermarkStore()

    def deps(self) -> PipelineDeps:
        async def no_sleep(_seconds: float) -> None:
            return None

        return PipelineDeps(
            quarantine=self.quarantine,
            archive=self.archive,
            ledger=self.ledger,
            markers=self.markers,
            watermarks=self.watermarks,
            cloud="commercial",
            sleep=no_sleep,
            rng=lambda: 0.5,
            clock=lambda: _T0,
        )


def _settings() -> IngestionSettings:
    return IngestionSettings(max_batch_size=5, max_wait_seconds=0.05)


class _ScriptedConsumer:
    """Delivers fixed batches, records each commit with what had been written by then."""

    def __init__(
        self, batches: list[EventBatch], sinks: _Sinks, *, end_after: bool = False
    ) -> None:
        self._batches = batches
        self._sinks = sinks
        self._end_after = end_after
        self._closed = asyncio.Event()
        self.commits: list[tuple[str, int, int]] = []  # (partition, last seq, quarantined so far)
        self.committed_all = asyncio.Event()

    async def run(
        self,
        handler: BatchHandler,
        *,
        max_batch_size: int,
        max_wait_seconds: float,
        on_committed: BatchCommitted | None = None,
    ) -> None:
        for batch in self._batches:
            await handler(batch)
            self.commits.append(
                (
                    batch.partition_id,
                    batch.events[-1].sequence_number,
                    len(self._sinks.quarantine.effects),
                )
            )
            if on_committed is not None:
                await on_committed(batch)
        self.committed_all.set()
        if not self._end_after:
            await self._closed.wait()

    async def close(self) -> None:
        self._closed.set()


def _garbage(seq: int) -> ConsumedEvent:
    return ConsumedEvent(body=_GARBAGE, offset=str(seq), sequence_number=seq, enqueued_time=_T0)


def _event(record: logging.LogRecord) -> object:
    return getattr(record, "event", None)


def _checkpoint_logs(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [r for r in caplog.records if _event(r) == "ingestion.batch_checkpointed"]


async def _until(predicate: Any, *, seconds: float = 5.0) -> None:
    deadline = asyncio.get_running_loop().time() + seconds
    while not predicate():
        assert asyncio.get_running_loop().time() < deadline, "condition not reached in time"
        await asyncio.sleep(0.01)


async def test_handle_batch_processes_then_the_port_commits_after_it() -> None:
    sinks = _Sinks()
    batch = EventBatch(partition_id="3", events=(_garbage(0), _garbage(1)))
    scripted = _ScriptedConsumer([batch], sinks)
    consumer = IngestionConsumer(scripted, sinks.deps(), _settings())

    task = asyncio.create_task(consumer.run(handle_signals=False))
    await asyncio.wait_for(scripted.committed_all.wait(), 5)
    consumer.request_shutdown()
    assert await asyncio.wait_for(task, 5) == 0

    # The commit was recorded after the handler returned, so both quarantine writes were done.
    assert len(scripted.commits) == 1
    partition, last_sequence, quarantined_at_commit = scripted.commits[0]
    assert (partition, last_sequence) == ("3", 1)
    assert quarantined_at_commit == len(sinks.quarantine.effects) > 0


async def test_handle_batch_returns_the_batch_result_and_none_for_an_empty_batch() -> None:
    sinks = _Sinks()
    consumer = IngestionConsumer(object(), sinks.deps(), _settings())

    result = await consumer.handle_batch(EventBatch(partition_id="3", events=(_garbage(7),)))

    assert isinstance(result, BatchResult)
    assert result.quarantined_total == 1
    assert result.checkpoint == "3:7"
    assert await consumer.handle_batch(EventBatch(partition_id="3", events=())) is None


async def test_malformed_message_is_quarantined_and_the_position_committed() -> None:
    sinks = _Sinks()
    stream = InMemoryEventStream(("0", "1"))
    stream.publish("1", _GARBAGE)
    consumer = IngestionConsumer(stream.consumer("normalizer"), sinks.deps(), _settings())

    task = asyncio.create_task(consumer.run(handle_signals=False))
    await _until(lambda: stream.committed_offset("normalizer", "1") is not None)
    consumer.request_shutdown()

    assert await asyncio.wait_for(task, 5) == 0
    assert len(sinks.quarantine.effects) == 1
    assert stream.committed_offset("normalizer", "1") == "0"


async def test_nothing_is_committed_when_processing_raises() -> None:
    sinks = _Sinks()
    sinks.quarantine.fail_transient(1)
    stream = InMemoryEventStream(("0", "1"))
    stream.publish("0", _GARBAGE)
    consumer = IngestionConsumer(stream.consumer("normalizer"), sinks.deps(), _settings())

    with pytest.raises(DependencyTransientError):
        await asyncio.wait_for(consumer.run(handle_signals=False), 5)

    assert stream.committed_offset("normalizer", "0") is None


class _RedeliveringConsumer:
    """Like an SDK receiver: a handler error is swallowed, the batch is redelivered from the last
    commit and ``run`` keeps going until ``close()``."""

    def __init__(self, batch: EventBatch) -> None:
        self._batch = batch
        self._closed = asyncio.Event()
        self.committed = False
        self.attempts = 0
        self.failures = 0
        self.redeliver = asyncio.Event()  # the test opens the gate once it has asserted

    async def run(
        self,
        handler: BatchHandler,
        *,
        max_batch_size: int,
        max_wait_seconds: float,
        on_committed: BatchCommitted | None = None,
    ) -> None:
        while not self._closed.is_set():
            if self.committed:
                await asyncio.sleep(0.005)
                continue
            self.attempts += 1
            try:
                await handler(self._batch)
            except DependencyTransientError:
                self.failures += 1
                await self.redeliver.wait()  # released and re-claimed, on the test's cue
                continue
            self.committed = True
            if on_committed is not None:
                await on_committed(self._batch)

    async def close(self) -> None:
        self._closed.set()


async def test_a_pipeline_failure_does_not_end_run_and_the_batch_is_redelivered(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger="neurosphere.workers.ingestion")
    sinks = _Sinks()
    sinks.quarantine.fail_transient(1)
    batch = EventBatch(partition_id="0", events=(_garbage(0),))
    redelivering = _RedeliveringConsumer(batch)
    consumer = IngestionConsumer(redelivering, sinks.deps(), _settings())

    task = asyncio.create_task(consumer.run(handle_signals=False))
    await _until(lambda: redelivering.failures == 1)
    assert not redelivering.committed, "a failed batch must not be checkpointed"
    assert not task.done(), "a transient pipeline error must not end the ingestion process"
    assert not _checkpoint_logs(caplog), "a failed batch must not log as checkpointed"

    redelivering.redeliver.set()  # only now may the double redeliver
    await _until(lambda: redelivering.committed)  # redelivered, processed, checkpointed
    assert redelivering.attempts == 2
    assert not task.done()
    consumer.request_shutdown()

    assert await asyncio.wait_for(task, 5) == 0
    assert len(sinks.quarantine.effects) == 1
    assert len(_checkpoint_logs(caplog)) == 1


async def test_a_committed_batch_logs_batch_checkpointed_once_after_the_commit(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger="neurosphere.workers.ingestion")
    sinks = _Sinks()
    scripted = _ScriptedConsumer([EventBatch(partition_id="3", events=(_garbage(0),))], sinks)
    consumer = IngestionConsumer(scripted, sinks.deps(), _settings())

    task = asyncio.create_task(consumer.run(handle_signals=False))
    await asyncio.wait_for(scripted.committed_all.wait(), 5)
    consumer.request_shutdown()
    assert await asyncio.wait_for(task, 5) == 0

    (record,) = _checkpoint_logs(caplog)
    assert record.levelno == logging.INFO
    assert record.getMessage() == "batch checkpointed"
    assert not [r for r in caplog.records if _event(r) == "ingestion.batch_processed"]
    assert record.__dict__["quarantined"] == 1
    assert (record.__dict__["accepted"], record.__dict__["duplicates"]) == (0, 0)
    assert "outcome" in record.__dict__
    assert "late" in record.__dict__


async def test_batches_of_two_partitions_each_log_their_own_result(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger="neurosphere.workers.ingestion")
    sinks = _Sinks()
    stream = InMemoryEventStream(("0", "1"))
    stream.publish("0", _GARBAGE)
    stream.publish("1", _GARBAGE)
    stream.publish("1", _GARBAGE)
    consumer = IngestionConsumer(stream.consumer("normalizer"), sinks.deps(), _settings())

    task = asyncio.create_task(consumer.run(handle_signals=False))
    await _until(lambda: len(_checkpoint_logs(caplog)) == 2)
    consumer.request_shutdown()
    assert await asyncio.wait_for(task, 5) == 0

    assert sorted(r.__dict__["quarantined"] for r in _checkpoint_logs(caplog)) == [1, 2]


class _GatedConsumer(IngestionConsumer):
    """Blocks inside ``handle_batch`` so a test can request shutdown mid-batch."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.entered = asyncio.Event()
        self.release = asyncio.Event()

    async def handle_batch(self, batch: EventBatch) -> BatchResult | None:
        self.entered.set()
        await self.release.wait()
        return await super().handle_batch(batch)


async def test_shutdown_finishes_the_in_flight_batch_and_exits_zero() -> None:
    sinks = _Sinks()
    stream = InMemoryEventStream(("0", "1"))
    stream.publish("0", _GARBAGE)
    consumer = _GatedConsumer(stream.consumer("normalizer"), sinks.deps(), _settings())

    task = asyncio.create_task(consumer.run(handle_signals=False))
    await asyncio.wait_for(consumer.entered.wait(), 5)
    consumer.request_shutdown()
    await asyncio.sleep(0.05)
    assert not task.done(), "the in-flight batch must finish before the consumer stops"
    assert consumer.draining
    consumer.release.set()

    assert await asyncio.wait_for(task, 5) == 0
    assert len(sinks.quarantine.effects) == 1
    assert stream.committed_offset("normalizer", "0") == "0"


async def test_an_unexpected_end_of_the_receiver_exits_one() -> None:
    sinks = _Sinks()
    scripted = _ScriptedConsumer([], sinks, end_after=True)
    consumer = IngestionConsumer(scripted, sinks.deps(), _settings())

    assert await asyncio.wait_for(consumer.run(handle_signals=False), 5) == 1


async def test_a_receiver_crash_propagates() -> None:
    class Crashing:
        async def run(
            self,
            handler: BatchHandler,
            *,
            max_batch_size: int,
            max_wait_seconds: float,
            on_committed: BatchCommitted | None = None,
        ) -> None:
            raise DependencyTransientError("receiver died")

        async def close(self) -> None:
            return None

    consumer = IngestionConsumer(Crashing(), _Sinks().deps(), _settings())

    with pytest.raises(DependencyTransientError):
        await asyncio.wait_for(consumer.run(handle_signals=False), 5)


def test_coercion_keeps_port_consumers_wraps_sdk_shaped_clients_and_refuses_the_rest() -> None:
    stream = InMemoryEventStream(("0", "1"))
    port: EventConsumer = stream.consumer("g")
    assert as_event_consumer(port) is port

    class SdkShaped:
        async def receive_batch(self, **kwargs: Any) -> None:
            return None

        async def close(self) -> None:
            return None

    wrapped = as_event_consumer(SdkShaped())
    assert type(wrapped).__name__ == "EventHubsEventConsumer"
    assert isinstance(wrapped, EventConsumer)

    with pytest.raises(TypeError):
        as_event_consumer(object())


async def test_coercion_happens_in_run_not_in_the_constructor() -> None:
    consumer = IngestionConsumer(object(), _Sinks().deps(), _settings())  # must not raise

    with pytest.raises(TypeError):
        await consumer.run(handle_signals=False)
