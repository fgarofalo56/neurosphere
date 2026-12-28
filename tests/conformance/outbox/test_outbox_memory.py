"""The outbox check table on the in-memory twins, and broken twins that must fail it."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import Any

import pytest
from neurosphere_workers.projections.outbox.stores import (
    InMemoryCheckpointStore,
    InMemoryOutboxStore,
)
from neurosphere_workers.runtime.checkpoint import (
    InMemoryCheckpointStore as InMemoryRuntimeCheckpoints,
)


def _load() -> Any:
    name = "dp_outbox_checks"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(
        name, Path(__file__).resolve().with_name("outbox_checks.py")
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


checks: Any = _load()


def _world(outbox: Any = None, checkpoints: Any = None) -> Any:
    stores: dict[str, InMemoryRuntimeCheckpoints] = {}
    return (
        outbox or InMemoryOutboxStore(),
        checkpoints or InMemoryCheckpointStore(),
        lambda customer: stores.setdefault(customer, InMemoryRuntimeCheckpoints()),
    )


@pytest.mark.parametrize("name", sorted(checks.CHECKS))
async def test_in_memory_passes(name: str) -> None:
    await checks.CHECKS[name](_world())


class _Duplicating(InMemoryOutboxStore):
    async def read_after(self, customer_id: str, after: Any, limit: int) -> Any:
        """Inclusive of the cursor: repeats the last entry of every page."""
        found = await super().read_after(customer_id, None, 10_000)
        return [s for s in found if after is None or s.cursor >= after][:limit]


class _GoingBack(InMemoryCheckpointStore):
    async def advance(self, sink: str, customer_id: str, cursor: Any) -> None:
        self._cursors[(sink, customer_id)] = cursor


async def test_a_reader_that_repeats_entries_fails() -> None:
    with pytest.raises(AssertionError):
        await checks.CHECKS["pages_never_skip_or_repeat"](_world(outbox=_Duplicating()))


async def test_a_checkpoint_that_moves_backwards_fails() -> None:
    with pytest.raises(AssertionError):
        await checks.CHECKS["checkpoint_never_moves_backwards"](_world(checkpoints=_GoingBack()))
