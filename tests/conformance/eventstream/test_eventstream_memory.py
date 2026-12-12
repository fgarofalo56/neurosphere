"""PRP-88 item 2: the shared EventConsumer checks run against the in-memory oracle.

A deliberately broken consumer (commits before the handler returns) proves the checks can fail.
"""

from __future__ import annotations

import asyncio
import importlib.util
import sys
from collections.abc import Sequence
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from neurosphere_core.eventstream import (
    BatchCommitted,
    BatchHandler,
    ConsumedEvent,
    EventBatch,
    EventConsumer,
    InMemoryEventConsumer,
    InMemoryEventStream,
)

_CHECKS = Path(__file__).resolve().with_name("checks.py")


def _load_checks() -> ModuleType:
    name = "conformance_eventstream_checks"
    spec = importlib.util.spec_from_file_location(name, _CHECKS)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


checks: Any = _load_checks()


class MemoryHarness:
    def __init__(self, stream: InMemoryEventStream | None = None) -> None:
        self.stream = InMemoryEventStream(("0", "1")) if stream is None else stream

    @property
    def partitions(self) -> Sequence[str]:
        return self.stream.partitions

    async def publish(self, partition_id: str, bodies: Sequence[bytes]) -> None:
        for body in bodies:
            self.stream.publish(partition_id, body)

    def new_consumer(self, group: str) -> EventConsumer:
        return self.stream.consumer(group)


class CommitFirstConsumer(InMemoryEventConsumer):
    """Broken twin: advances the committed position before the handler runs."""

    async def _process(
        self,
        handler: BatchHandler,
        partition_id: str,
        events: list[ConsumedEvent],
        on_committed: BatchCommitted | None = None,
    ) -> None:
        self._stream._commit(self._group, partition_id, events[-1])
        await super()._process(handler, partition_id, events, on_committed)


class BrokenHarness(MemoryHarness):
    def new_consumer(self, group: str) -> EventConsumer:
        return CommitFirstConsumer(self.stream, group)


class NotifyFirstConsumer(InMemoryEventConsumer):
    """Broken twin: tells ``on_committed`` before it commits."""

    async def _process(
        self,
        handler: BatchHandler,
        partition_id: str,
        events: list[ConsumedEvent],
        on_committed: BatchCommitted | None = None,
    ) -> None:
        batch = EventBatch(partition_id=partition_id, events=tuple(events))
        await handler(batch)
        if on_committed is not None:
            await on_committed(batch)
        self._stream._commit(self._group, partition_id, events[-1])


class NotifyAlwaysConsumer(InMemoryEventConsumer):
    """Broken twin: tells ``on_committed`` even when the handler failed."""

    async def _process(
        self,
        handler: BatchHandler,
        partition_id: str,
        events: list[ConsumedEvent],
        on_committed: BatchCommitted | None = None,
    ) -> None:
        batch = EventBatch(partition_id=partition_id, events=tuple(events))
        try:
            await handler(batch)
        finally:
            if on_committed is not None:
                await on_committed(batch)
        self._stream._commit(self._group, partition_id, events[-1])


class NotifyFirstHarness(MemoryHarness):
    def new_consumer(self, group: str) -> EventConsumer:
        return NotifyFirstConsumer(self.stream, group)


class NotifyAlwaysHarness(MemoryHarness):
    def new_consumer(self, group: str) -> EventConsumer:
        return NotifyAlwaysConsumer(self.stream, group)


class NoLeaseStream(InMemoryEventStream):
    """Broken twin: never refuses a lease, so every member of a group reads every partition."""

    def _acquire(self, group: str, partition_id: str, owner: object) -> bool:
        return True


class NoLeaseHarness(MemoryHarness):
    def __init__(self) -> None:
        super().__init__(NoLeaseStream(("0", "1")))


@pytest.mark.parametrize("name", sorted(checks.CHECKS))
async def test_memory_stream_passes(name: str) -> None:
    await checks.CHECKS[name](MemoryHarness())


@pytest.mark.parametrize(
    "name", ["commit_only_after_handler_returns", "redelivery_on_handler_error"]
)
async def test_commit_first_twin_fails(name: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(checks, "TIMEOUT", 1.0)
    with pytest.raises(AssertionError):
        await checks.CHECKS[name](BrokenHarness())


async def test_notify_first_twin_fails_the_after_commit_check(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(checks, "TIMEOUT", 1.0)
    with pytest.raises(AssertionError, match="before the position was committed"):
        await checks.CHECKS["on_committed_runs_after_the_commit"](NotifyFirstHarness())


async def test_notify_always_twin_fails_the_handler_failure_check() -> None:
    with pytest.raises(AssertionError, match="handler failed"):
        await checks.CHECKS["on_committed_not_called_when_the_handler_fails"](NotifyAlwaysHarness())


async def test_no_lease_twin_fails_the_group_member_check() -> None:
    with pytest.raises(AssertionError, match="read by two members at once"):
        await checks.CHECKS["one_group_member_per_partition"](NoLeaseHarness())


async def test_harness_timeout_attribute_overrides_the_default() -> None:
    harness = BrokenHarness()
    harness.timeout_seconds = 0.5  # type: ignore[attr-defined]
    with pytest.raises(AssertionError):  # fails fast: well inside the 10 s default
        await asyncio.wait_for(checks.CHECKS["commit_only_after_handler_returns"](harness), 5.0)


def test_checks_table_is_complete() -> None:
    assert set(checks.CHECKS) == {
        "delivers_in_order_per_partition",
        "commit_only_after_handler_returns",
        "redelivery_on_handler_error",
        "restart_resumes_from_committed_position",
        "groups_are_independent",
        "one_group_member_per_partition",
        "on_committed_runs_after_the_commit",
        "on_committed_not_called_when_the_handler_fails",
    }
