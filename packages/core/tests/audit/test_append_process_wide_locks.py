"""PRP-109 D4 rework: the chain lock registry is process-wide, so repositories built separately
(the API and each worker role) serialize appends to one chain, and it is keyed per event loop so
a lock is never shared between loops.
"""

from __future__ import annotations

import asyncio
from typing import Any

from neurosphere_core.audit import AuditRepository, InMemoryAuditStore
from neurosphere_core.audit.repository import PROCESS_CHAIN_LOCKS, ChainLocks

from .audit_helpers import CHAIN, StepClock, mixed_drafts, sequential_ids


class _CountingSleep:
    def __init__(self) -> None:
        self.calls = 0

    async def __call__(self, delay: float) -> None:
        self.calls += 1
        await asyncio.sleep(0)


def _default_repo(store: InMemoryAuditStore, sleep: _CountingSleep, prefix: str) -> AuditRepository:
    counter = iter(range(1, 10_000))

    def ids() -> str:
        return f"{prefix}-0000-4000-8000-{next(counter):012d}"

    return AuditRepository(store, clock=StepClock(), id_factory=ids, sleep=sleep)


async def test_two_default_repositories_in_one_loop_never_collide() -> None:
    store = InMemoryAuditStore()
    sleep = _CountingSleep()
    first = _default_repo(store, sleep, "aaaaaaaa")
    second = _default_repo(store, sleep, "bbbbbbbb")
    drafts = mixed_drafts(30)
    writes = [(first if i % 2 else second).append(CHAIN, d) for i, d in enumerate(drafts)]
    records = await asyncio.gather(*writes)
    assert sorted(r.sequence for r in records) == list(range(30))
    assert store.sequence_conflicts == 0
    assert sleep.calls == 0
    assert (await first.verify(CHAIN)).ok
    assert len(PROCESS_CHAIN_LOCKS) == 0


async def test_injected_registry_isolates_repositories() -> None:
    store = InMemoryAuditStore()
    locks = ChainLocks()
    repo = AuditRepository(store, clock=StepClock(), id_factory=sequential_ids(), locks=locks)
    await repo.append(CHAIN, mixed_drafts(1)[0])
    assert len(locks) == 0
    assert repo._chain_locks is locks  # pyright: ignore[reportPrivateUsage]


def _append_burst(store: InMemoryAuditStore, count: int) -> list[int]:
    """Run ``count`` concurrent appends on a fresh event loop; return the sequences written."""

    async def run() -> list[int]:
        sleep = _CountingSleep()
        first = _default_repo(store, sleep, "cccccccc")
        second = _default_repo(store, sleep, "dddddddd")
        writes = [
            (first if i % 2 else second).append(CHAIN, d) for i, d in enumerate(mixed_drafts(count))
        ]
        records = await asyncio.gather(*writes)
        assert sleep.calls == 0
        return [r.sequence for r in records]

    return asyncio.run(run())


def test_separate_event_loops_do_not_share_locks() -> None:
    store = InMemoryAuditStore()
    one = _append_burst(store, 10)
    two = _append_burst(store, 10)  # a second asyncio.run reuses the process-wide registry
    assert sorted(one) == list(range(10))
    assert sorted(two) == list(range(10, 20))
    assert store.sequence_conflicts == 0
    assert len(PROCESS_CHAIN_LOCKS) == 0


def test_lock_entries_are_keyed_per_loop() -> None:
    locks = ChainLocks()
    seen: list[Any] = []

    async def grab() -> None:
        async with locks.hold(CHAIN):
            seen.append(locks._entries_for(asyncio.get_running_loop()))  # pyright: ignore[reportPrivateUsage]

    asyncio.run(grab())
    asyncio.run(grab())
    assert seen[0] is not seen[1]
    assert len(locks) == 0
