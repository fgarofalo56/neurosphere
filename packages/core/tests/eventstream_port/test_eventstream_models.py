"""PRP-88 item 2: event-stream port models and in-memory details."""

from __future__ import annotations

import dataclasses
import subprocess
import sys

import pytest
from neurosphere_core.eventstream import (
    ConsumedEvent,
    EventBatch,
    EventConsumer,
    InMemoryEventStream,
)


def test_models_are_frozen() -> None:
    event = ConsumedEvent(body=b"x", offset="0", sequence_number=0, enqueued_time=None)
    with pytest.raises(dataclasses.FrozenInstanceError):
        event.body = b"y"  # type: ignore[misc]
    batch = EventBatch(partition_id="0", events=[event])
    with pytest.raises(dataclasses.FrozenInstanceError):
        batch.partition_id = "1"  # type: ignore[misc]


def test_publish_assigns_offsets_and_times() -> None:
    stream = InMemoryEventStream(("a",))
    first = stream.publish("a", b"one")
    second = stream.publish("a", b"two")
    assert (first.offset, second.offset) == ("0", "1")
    assert second.sequence_number == 1
    assert second.enqueued_time is not None


def test_unknown_partition_and_bad_construction() -> None:
    stream = InMemoryEventStream(("a",))
    with pytest.raises(ValueError, match="unknown partition"):
        stream.publish("b", b"x")
    with pytest.raises(ValueError, match="partitions"):
        InMemoryEventStream(())
    with pytest.raises(ValueError, match="distinct"):
        InMemoryEventStream(("a", "a"))


async def test_run_returns_after_close_and_commits_offsets() -> None:
    import asyncio

    stream = InMemoryEventStream(("a",))
    stream.publish("a", b"one")
    consumer = stream.consumer("g")
    assert isinstance(consumer, EventConsumer)
    seen: list[bytes] = []

    async def handler(batch: EventBatch) -> None:
        seen.extend(e.body for e in batch.events)
        await consumer.close()

    await asyncio.wait_for(consumer.run(handler, max_batch_size=5, max_wait_seconds=0.01), 5)
    assert seen == [b"one"]
    assert stream.committed_offset("g", "a") == "0"
    assert stream.committed_offset("other", "a") is None


async def test_rejects_zero_batch_size() -> None:
    consumer = InMemoryEventStream(("a",)).consumer("g")

    async def handler(batch: EventBatch) -> None:
        return None

    with pytest.raises(ValueError, match="max_batch_size"):
        await consumer.run(handler, max_batch_size=0, max_wait_seconds=0.01)


def test_import_loads_no_vendor_sdk() -> None:
    code = (
        "import sys, neurosphere_core.eventstream, neurosphere_core.objectstore;"
        "bad = sorted(m for m in sys.modules if m.split('.')[0] in "
        "{'azure','boto3','botocore','aiobotocore','asyncpg','aiokafka'} "
        "or m.startswith('google.cloud') or m.startswith('google.auth'));"
        "print(bad[:5]); raise SystemExit(1 if bad else 0)"
    )
    result = subprocess.run(  # noqa: S603 - fixed argv, no untrusted input
        [sys.executable, "-c", code], capture_output=True, text=True
    )
    assert result.returncode == 0, result.stdout + result.stderr


async def test_a_failing_on_committed_callback_is_logged_and_does_not_stop_run(
    caplog: pytest.LogCaptureFixture,
) -> None:
    import asyncio

    stream = InMemoryEventStream(("a",))
    stream.publish("a", b"one")
    consumer = stream.consumer("g")
    seen_commit: list[str | None] = []

    async def handler(batch: EventBatch) -> None:
        return None

    async def failing(batch: EventBatch) -> None:
        seen_commit.append(stream.committed_offset("g", "a"))
        raise RuntimeError("callback bug")

    task = asyncio.create_task(
        consumer.run(handler, max_batch_size=5, max_wait_seconds=0.01, on_committed=failing)
    )
    for _ in range(500):
        if seen_commit:
            break
        await asyncio.sleep(0.01)
    stream.publish("a", b"two")
    for _ in range(500):
        if len(seen_commit) == 2:
            break
        await asyncio.sleep(0.01)
    assert not task.done(), "a failing callback must not stop run"
    assert seen_commit == ["0", "1"]  # the commit was already visible inside the callback
    assert "on_committed callback failed" in caplog.text
    await consumer.close()
    await asyncio.wait_for(task, 5)
    assert stream.committed_offset("g", "a") == "1"  # never redelivered
