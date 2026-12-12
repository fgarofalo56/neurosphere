"""The shared audit checks on the in-memory twin, and broken twins that must fail them."""

from __future__ import annotations

import importlib.util
import sys
from collections.abc import Mapping
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from neurosphere_core.audit import InMemoryAuditStore, TailConflictError, TailPointer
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
    with pytest.raises(pytest.fail.Exception):  # when this stops failing, drop the exception
        await checks.CHECKS[name](InMemoryAuditStore())


@pytest.mark.parametrize(
    ("broken", "name"),
    [
        (OverwritingStore, "create_only"),
        (OverwritingStore, "one_winner_per_sequence"),
        (OverwritingStore, "concurrent_appends_leave_no_gap"),
        (UnguardedTailStore, "tail_compare_and_swap"),
        (UnguardedTailStore, "one_winner_per_tail_etag"),
        (UnguardedTailStore, "missing_tail_is_never_created_by_a_replace"),
        (LeakingStore, "chains_are_isolated"),
    ],
)
async def test_broken_audit_store_fails(broken: type[InMemoryAuditStore], name: str) -> None:
    with pytest.raises((AssertionError, pytest.fail.Exception)):
        await checks.CHECKS[name](broken())


async def test_memory_reports_a_missing_tail_as_a_conflict() -> None:
    """Unlike the database stores, which tell a missing tail from a stale one."""
    store = InMemoryAuditStore()
    with pytest.raises(TailConflictError):
        await store.write_tail(checks.pointer(checks.new_chain(), 1), if_match="unknown")
