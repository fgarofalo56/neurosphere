"""PRP-88 item 2: the shared EventConsumer checks run against the in-memory oracle.

A deliberately broken consumer (commits before the handler returns) proves the checks can fail.
"""

from __future__ import annotations

import importlib.util
import sys
from collections.abc import Sequence
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from neurosphere_core.eventstream import (
    BatchHandler,
    ConsumedEvent,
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
    def __init__(self) -> None:
        self.stream = InMemoryEventStream(("0", "1"))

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
        self, handler: BatchHandler, partition_id: str, events: list[ConsumedEvent]
    ) -> None:
        self._stream._commit(self._group, partition_id, events[-1])
        await super()._process(handler, partition_id, events)


class BrokenHarness(MemoryHarness):
    def new_consumer(self, group: str) -> EventConsumer:
        return CommitFirstConsumer(self.stream, group)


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


def test_checks_table_is_complete() -> None:
    assert set(checks.CHECKS) == {
        "delivers_in_order_per_partition",
        "commit_only_after_handler_returns",
        "redelivery_on_handler_error",
        "restart_resumes_from_committed_position",
        "groups_are_independent",
        "one_group_member_per_partition",
    }
