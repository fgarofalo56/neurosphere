"""The shared audit checks on the in-memory twin, and broken twins that must fail them."""

from __future__ import annotations

import importlib.util
import sys
from collections.abc import Mapping
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from neurosphere_core.audit import (
    InMemoryAuditStore,
    TailConflictError,
    TailPointer,
)
from neurosphere_core.audit.store import TAIL_ID

_CHECKS = Path(__file__).resolve().with_name("audit_checks.py")


def _load_checks() -> ModuleType:
    name = "conformance_audit_checks_memory"
    spec = importlib.util.spec_from_file_location(name, _CHECKS)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


checks: Any = _load_checks()


class OverwritingStore(InMemoryAuditStore):
    """Broken: writing a taken sequence replaces the record."""

    async def create_record(
        self, chain_id: str, sequence: int, document: Mapping[str, Any]
    ) -> None:
        await self._io()
        self.simulate_overwrite(chain_id, sequence, document)


class UnguardedTailStore(InMemoryAuditStore):
    """Broken: the tail is replaced whatever the etag."""

    async def write_tail(self, tail: TailPointer, *, if_match: str | None) -> None:
        await self._io()
        self._docs[(tail.chain_id, TAIL_ID)] = tail.model_dump_json()
        self._etags[(tail.chain_id, TAIL_ID)] = self._next_etag()


class LeakingStore(InMemoryAuditStore):
    """Broken: a range returns the records of every chain."""

    async def query_range(self, chain_id: str, start: int, stop: int) -> list[dict[str, Any]]:
        chains = {chain for chain, _ in self._docs}
        found = [d for c in chains for d in await super().query_range(c, start, stop)]
        return sorted(found, key=lambda d: d["sequence"])


@pytest.mark.parametrize("name", sorted(checks.CHECKS))
async def test_audit_memory_passes(name: str) -> None:
    if name not in checks.KNOWN_MEMORY_DIFFERENCES:
        await checks.CHECKS[name](InMemoryAuditStore())
        return
    with pytest.raises(pytest.fail.Exception) as caught:  # if it passes, drop the exception
        await checks.CHECKS[name](InMemoryAuditStore())
    function, code = checks.failing_code(caught)
    assert function == f"check_{name}"
    assert code.startswith('with pytest.raises(ValueError, match="do not match"):')


@pytest.mark.parametrize(
    ("broken", "name", "failing"),
    [
        (OverwritingStore, "create_only", "with pytest.raises(SequenceTakenError):"),
        (OverwritingStore, "one_winner_per_sequence", "assert len(winners) == 1"),
        (
            OverwritingStore,
            "concurrent_appends_leave_no_gap",
            "assert sorted(r.sequence for r in records) == list(range(18))",
        ),
        (
            UnguardedTailStore,
            "tail_compare_and_swap",
            "with pytest.raises(TailConflictError):",
        ),
        (UnguardedTailStore, "one_winner_per_tail_etag", "assert len(moved) == 1"),
        (UnguardedTailStore, "missing_tail_is_never_created_by_a_replace", "assert refused"),
        (
            LeakingStore,
            "chains_are_isolated",
            'assert await store.query_range(chain, 0, 100) == [document(chain, 0, owner="a")]',
        ),
    ],
)
async def test_broken_audit_store_fails(
    broken: type[InMemoryAuditStore], name: str, failing: str
) -> None:
    """The check fails, and at the statement that is there to catch this defect."""
    with pytest.raises((AssertionError, pytest.fail.Exception)) as caught:
        await checks.CHECKS[name](broken())
    function, code = checks.failing_code(caught)
    assert function == f"check_{name}"
    assert code.startswith(failing)


async def test_memory_reports_a_missing_tail_as_a_conflict() -> None:
    """Unlike the database stores, which tell a missing tail from a stale one."""
    store = InMemoryAuditStore()
    with pytest.raises(TailConflictError):
        await store.write_tail(checks.pointer(checks.new_chain(), 1), if_match="unknown")
