"""The shared revocation checks on the in-memory twin, and on broken stores they must catch."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from neurosphere_core.auth.revocation.model import RevocationEntry, revocation_document_id
from neurosphere_core.auth.revocation.store import InMemoryRevocationStore


def _load_checks() -> ModuleType:
    name = "conformance_revocation_checks_memory"
    path = Path(__file__).resolve().with_name("revocation_checks.py")
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


checks: Any = _load_checks()

#: The twin is keyed by document id, which holds only the pseudonym, so it answers with the entry
#: of a principal that differs in cloud, customer or kind. ``CachedRevocationChecker`` refuses
#: such an entry. The real stores are partitioned by the whole principal id.
TWIN_DIFFERENCES = {"principals_are_isolated"}
CHECK_FAILED = (AssertionError, pytest.fail.Exception)
RETENTION = 120_000


async def _run(name: str, store_type: type[InMemoryRevocationStore]) -> None:
    now = [1_800_000_000.0]

    async def elapse(principal_id: str, fraction: float) -> None:
        now[0] += fraction * RETENTION

    store = store_type(retention_seconds=RETENTION, clock=lambda: now[0])
    await checks.CHECKS[name](checks.RevocationWorld(store=store, elapse=elapse))


@pytest.mark.parametrize("name", sorted(set(checks.CHECKS) - TWIN_DIFFERENCES))
async def test_memory_passes(name: str) -> None:
    await _run(name, InMemoryRevocationStore)


@pytest.mark.parametrize("name", sorted(TWIN_DIFFERENCES))
async def test_memory_difference_still_exists(name: str) -> None:
    with pytest.raises(CHECK_FAILED):
        await _run(name, InMemoryRevocationStore)


class _IgnoresExpiry(InMemoryRevocationStore):
    """Returns whatever is stored, as a read without the expiry filter would."""

    def _live(self, principal_id: str) -> RevocationEntry | None:
        found = self._entries.get(revocation_document_id(principal_id))
        return None if found is None else found[0]


class _KeepsTheFirstExpiry(InMemoryRevocationStore):
    """An update leaves the expiry of the row alone, so a block can lapse."""

    def _store(self, entry: RevocationEntry) -> None:
        key = revocation_document_id(entry.principal_id)
        before = self._entries.get(key)
        super()._store(entry)
        if before is not None:
            self._entries[key] = (entry, before[1])


@pytest.mark.parametrize(
    ("broken", "name"),
    [
        (_IgnoresExpiry, "entry_expires"),
        (_IgnoresExpiry, "lift_restores_retention"),
        (_KeepsTheFirstExpiry, "block_clears_the_expiry"),
        (_KeepsTheFirstExpiry, "write_restarts_retention"),
    ],
)
async def test_a_wrong_expiry_is_caught(broken: type[InMemoryRevocationStore], name: str) -> None:
    await _run("latest_revocation_wins", broken)  # broken in one way only
    with pytest.raises(CHECK_FAILED):
        await _run(name, broken)
