"""PRP-109 D4: concurrent appends to one chain are serialized in-process and back off across
processes; the chain stays contiguous and verifiable, and an exhausted budget still fails closed.

No wall-clock sleeps: every repository here gets an injected ``sleep`` that records the delay
and only yields to the event loop.
"""

from __future__ import annotations

import asyncio
import itertools
from collections.abc import Callable, Mapping
from typing import Any

import pytest
from neurosphere_core.audit import AuditRepository, InMemoryAuditStore
from neurosphere_core.audit.repository import (
    DEFAULT_BACKOFF_CAP_SECONDS,
    DEFAULT_MAX_APPEND_ATTEMPTS,
    ChainLocks,
)
from neurosphere_core.errors import DependencyTransientError

from .audit_helpers import CHAIN, StepClock, mixed_drafts, sequential_ids


class _RecordingSleep:
    """Injected ``sleep``: records each requested delay and yields once, never waits."""

    def __init__(self) -> None:
        self.delays: list[float] = []

    async def __call__(self, delay: float) -> None:
        self.delays.append(delay)
        await asyncio.sleep(0)


def _ceiling(high: float) -> float:
    """Deterministic jitter: always the top of the window, so tests can check the curve."""
    return high


def _repo(store: InMemoryAuditStore, sleep: _RecordingSleep, **kwargs: Any) -> AuditRepository:
    kwargs.setdefault("id_factory", sequential_ids())
    # Each repository here stands for its own process, so it gets its own lock registry; the
    # process-wide default is covered in test_append_process_wide_locks.py.
    kwargs.setdefault("locks", ChainLocks())
    return AuditRepository(store, clock=StepClock(), sleep=sleep, **kwargs)


def _prefixed_ids(prefix: str) -> Callable[[], str]:
    counter = itertools.count(1)

    def make() -> str:
        return f"{prefix}-0000-4000-8000-{next(counter):012d}"

    return make


def _lock_entries(repo: AuditRepository) -> int:
    return len(repo._chain_locks)  # pyright: ignore[reportPrivateUsage]


class _RivalStore(InMemoryAuditStore):
    """Simulates another process: before each of the next ``rounds`` creates, a rival
    repository (its own lock, like a second replica) appends to the same chain first, so the
    caller's sequence is always taken. Deterministic, no timing involved."""

    def __init__(self, rounds: int) -> None:
        super().__init__()
        self.rounds = rounds
        self._rival_sleep = _RecordingSleep()
        self.rival = _repo(self, self._rival_sleep)
        self._rival_busy = False
        self._rival_drafts = iter(mixed_drafts(1000))

    async def create_record(
        self, chain_id: str, sequence: int, document: Mapping[str, Any]
    ) -> None:
        if self.rounds > 0 and not self._rival_busy:
            self.rounds -= 1
            self._rival_busy = True
            try:
                await self.rival.append(chain_id, next(self._rival_drafts))
            finally:
                self._rival_busy = False
        await super().create_record(chain_id, sequence, document)


class _GatedStore(InMemoryAuditStore):
    """``create_record`` waits on ``gate`` while it is closed, to hold a chain lock open."""

    def __init__(self) -> None:
        super().__init__()
        self.gate = asyncio.Event()
        self.gate.set()
        self.entered = asyncio.Event()
        self.only_chain: str | None = None  # gate just this chain when set

    async def create_record(
        self, chain_id: str, sequence: int, document: Mapping[str, Any]
    ) -> None:
        if self.only_chain in (None, chain_id):
            self.entered.set()
            await self.gate.wait()
        await super().create_record(chain_id, sequence, document)


# -- in-process serialization ------------------------------------------------------------------


async def test_concurrent_appends_through_one_repository_never_collide() -> None:
    store = InMemoryAuditStore()
    sleep = _RecordingSleep()
    repo = _repo(store, sleep)
    records = await asyncio.gather(*(repo.append(CHAIN, d) for d in mixed_drafts(20)))
    assert sorted(r.sequence for r in records) == list(range(20))
    assert store.sequence_conflicts == 0  # serialized: no in-process write ever raced
    assert sleep.delays == []  # so nothing ever backed off
    verification = await repo.verify(CHAIN)
    assert verification.ok and verification.records_checked == 20
    assert _lock_entries(repo) == 0


async def test_separate_chains_are_not_serialized_against_each_other() -> None:
    store = _GatedStore()
    repo = _repo(store, _RecordingSleep())
    store.only_chain = "chain.a"
    store.gate.clear()
    blocked = asyncio.create_task(repo.append("chain.a", mixed_drafts(1)[0]))
    await store.entered.wait()
    # chain.a holds its lock inside the store; chain.b must not wait for it.
    other = await asyncio.wait_for(repo.append("chain.b", mixed_drafts(1)[0]), timeout=5)
    assert other.sequence == 0 and not blocked.done()
    store.gate.set()
    assert (await blocked).sequence == 0


# -- cross-process collisions ------------------------------------------------------------------


async def test_two_repositories_racing_on_one_chain_all_succeed_with_backoff() -> None:
    store = InMemoryAuditStore()
    sleep_a, sleep_b = _RecordingSleep(), _RecordingSleep()
    first = _repo(store, sleep_a)
    second = _repo(store, sleep_b, id_factory=_prefixed_ids("ffffffff"))
    drafts = mixed_drafts(30)
    writes = [(first if i % 2 else second).append(CHAIN, d) for i, d in enumerate(drafts)]
    records = await asyncio.gather(*writes)
    assert sorted(r.sequence for r in records) == list(range(30))
    assert store.sequence_conflicts > 0  # the two "processes" really collided
    backoffs = sleep_a.delays + sleep_b.delays
    assert backoffs  # and every collision was followed by a backoff, not an immediate retry
    assert all(0.0 <= d <= DEFAULT_BACKOFF_CAP_SECONDS for d in backoffs)
    verification = await first.verify(CHAIN)
    assert verification.ok and verification.records_checked == 30
    assert len({d["audit_id"] for d in store.raw_documents(CHAIN)}) == 30


async def test_injected_collisions_back_off_exponentially_then_succeed() -> None:
    store = _RivalStore(rounds=5)
    sleep = _RecordingSleep()
    repo = _repo(store, sleep, max_attempts=6, backoff_base=0.01, backoff_cap=0.05, jitter=_ceiling)
    record = await repo.append(CHAIN, mixed_drafts(1)[0])
    assert record.sequence == 5  # the rival took 0..4; ours links on top of them
    assert store.sequence_conflicts == 5
    assert sleep.delays == pytest.approx([0.01, 0.02, 0.04, 0.05, 0.05])  # doubled, then capped
    verification = await repo.verify(CHAIN)
    assert verification.ok and verification.records_checked == 6


async def test_jitter_is_clamped_to_the_backoff_window() -> None:
    store = _RivalStore(rounds=2)
    sleep = _RecordingSleep()
    repo = _repo(
        store, sleep, backoff_base=0.01, backoff_cap=0.05, jitter=lambda high: high * 10 + 1
    )
    await repo.append(CHAIN, mixed_drafts(1)[0])
    assert sleep.delays == pytest.approx([0.01, 0.02])


async def test_default_jitter_stays_inside_the_window() -> None:
    store = _RivalStore(rounds=8)
    sleep = _RecordingSleep()
    repo = _repo(store, sleep, backoff_base=0.01, backoff_cap=0.05)
    await repo.append(CHAIN, mixed_drafts(1)[0])
    ceilings = [min(0.05, 0.01 * 2**n) for n in range(8)]
    assert len(sleep.delays) == 8
    assert all(0.0 <= d <= c for d, c in zip(sleep.delays, ceilings, strict=True))


async def test_exhausted_budget_still_fails_closed() -> None:
    store = _RivalStore(rounds=3)
    sleep = _RecordingSleep()
    repo = _repo(store, sleep, max_attempts=3)
    with pytest.raises(DependencyTransientError) as info:
        await repo.append(CHAIN, mixed_drafts(1)[0])
    assert info.value.reason == "audit_write_failed"
    assert len(sleep.delays) == 2  # backoff only between attempts, not after the last one
    verification = await repo.verify(CHAIN)
    assert verification.ok and verification.records_checked == 3  # only the rival's records
    assert _lock_entries(repo) == 0


def test_default_budget_bounds_the_total_backoff() -> None:
    repo = AuditRepository(InMemoryAuditStore())
    worst = sum(
        repo._backoff_delay(n)  # pyright: ignore[reportPrivateUsage]
        for n in range(1, DEFAULT_MAX_APPEND_ATTEMPTS)
    )
    assert worst < 5.0  # the jitter is random, but never above the window ceiling


@pytest.mark.parametrize(
    "kwargs", [{"backoff_base": -0.1}, {"backoff_base": 0.2, "backoff_cap": 0.1}]
)
def test_invalid_backoff_is_rejected(kwargs: dict[str, float]) -> None:
    with pytest.raises(ValueError, match="backoff"):
        AuditRepository(InMemoryAuditStore(), **kwargs)  # pyright: ignore[reportArgumentType]


# -- cancellation and lock lifecycle -----------------------------------------------------------


async def test_cancelled_waiter_leaves_the_chain_lock_usable() -> None:
    store = _GatedStore()
    repo = _repo(store, _RecordingSleep())
    store.gate.clear()
    holder = asyncio.create_task(repo.append(CHAIN, mixed_drafts(1)[0]))
    await store.entered.wait()
    waiter = asyncio.create_task(repo.append(CHAIN, mixed_drafts(2)[1]))
    await asyncio.sleep(0)  # let the waiter queue on the lock
    waiter.cancel()
    with pytest.raises(asyncio.CancelledError):
        await waiter
    store.gate.set()
    first = await holder
    after = await asyncio.wait_for(repo.append(CHAIN, mixed_drafts(3)[2]), timeout=5)
    assert (first.sequence, after.sequence) == (0, 1)
    assert (await repo.verify(CHAIN)).ok
    assert _lock_entries(repo) == 0


async def test_cancelled_holder_releases_the_chain_lock() -> None:
    store = _GatedStore()
    repo = _repo(store, _RecordingSleep())
    store.gate.clear()
    holder = asyncio.create_task(repo.append(CHAIN, mixed_drafts(1)[0]))
    await store.entered.wait()
    waiter = asyncio.create_task(repo.append(CHAIN, mixed_drafts(2)[1]))
    await asyncio.sleep(0)
    holder.cancel()
    with pytest.raises(asyncio.CancelledError):
        await holder
    store.gate.set()
    record = await asyncio.wait_for(waiter, timeout=5)
    assert record.sequence == 0  # the cancelled holder never wrote; no gap
    assert (await repo.verify(CHAIN)).ok
    assert _lock_entries(repo) == 0


async def test_lock_map_does_not_grow_with_the_number_of_chains() -> None:
    store = _GatedStore()
    repo = _repo(store, _RecordingSleep())
    for index in range(200):
        await repo.append(f"chain.seq-{index}", mixed_drafts(1)[0])
    assert _lock_entries(repo) == 0
    store.entered.clear()
    store.gate.clear()
    tasks = [
        asyncio.create_task(repo.append(f"chain.par-{i % 10}", d))
        for i, d in enumerate(mixed_drafts(50))
    ]
    await store.entered.wait()
    assert _lock_entries(repo) == 10  # only chains with an append in flight have an entry
    store.gate.set()
    await asyncio.gather(*tasks)
    assert _lock_entries(repo) == 0
    for i in range(10):
        assert (await repo.verify(f"chain.par-{i}")).records_checked == 5
