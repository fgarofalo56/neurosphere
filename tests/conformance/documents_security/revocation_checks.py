"""Shared checks for every ``RevocationStore``.

Each check takes a :class:`RevocationWorld` and uses principals of its own, so a shared table is
fine. Load this module by file path under a unique name. ``CHECKS`` is the suite.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import pytest
from neurosphere_core.auth.revocation.model import RevocationEntry
from neurosphere_core.auth.revocation.store import RevocationStore
from neurosphere_core.errors import DependencyTransientError, NotFoundError

_WRITERS = 6
T0 = datetime(2027, 1, 15, 8, 0, 0, 123456, tzinfo=UTC)


@dataclass(frozen=True)
class RevocationWorld:
    store: RevocationStore
    elapse: Callable[[str, float], Awaitable[None]]
    """Let that fraction of the retention pass for one principal. No sweeper may run."""


Check = Callable[[RevocationWorld], Awaitable[None]]


def new_principal() -> str:
    return f"commercial:contoso:entra:person:p-{uuid.uuid4().hex * 2}"


ADMIN = new_principal()


def at(seconds: float) -> datetime:
    return T0 + timedelta(seconds=seconds)


def revoked(principal: str, seconds: float = 0, *, reason: str = "test") -> RevocationEntry:
    return RevocationEntry(
        principal_id=principal, revoked_at=at(seconds), reason=reason, revoked_by=ADMIN
    )


def blocked(principal: str, seconds: float = 0) -> RevocationEntry:
    return RevocationEntry(
        principal_id=principal,
        revoked_at=at(seconds),
        reason="compromised",
        revoked_by=ADMIN,
        mode="until_lifted",
    )


async def _no_block(store: RevocationStore, principal: str) -> None:
    with pytest.raises(NotFoundError) as caught:
        await store.lift(principal, lifted_by=ADMIN, lifted_at=at(99))
    assert caught.value.reason == "no_active_block"


# --------------------------------------------------------------------------- entries


async def check_unknown_is_none(world: RevocationWorld) -> None:
    principal = new_principal()
    assert await world.store.get(principal) is None
    await _no_block(world.store, principal)
    for bad in ("", "alice", "commercial:contoso:entra:person:p-123"):
        with pytest.raises(ValueError, match="canonical"):
            await world.store.get(bad)


async def check_round_trip(world: RevocationWorld) -> None:
    for entry in (revoked(new_principal()), blocked(new_principal())):
        assert await world.store.put(entry) == entry
        assert await world.store.get(entry.principal_id) == entry


async def check_principals_are_isolated(world: RevocationWorld) -> None:
    """The ids differ only before the pseudonym, so the document ids are equal."""
    person = new_principal()
    others = [
        person.replace(":contoso:", ":fabrikam:"),
        person.replace("commercial:", "government:"),
        person.replace(":person:", ":principal:"),
    ]
    entry = blocked(person)
    await world.store.put(entry)
    for other in others:
        assert await world.store.get(other) is None
        await _no_block(world.store, other)
    assert await world.store.get(person) == entry


async def check_latest_revocation_wins(world: RevocationWorld) -> None:
    principal = new_principal()
    first, later = revoked(principal, 10), revoked(principal, 20, reason="later")
    await world.store.put(first)
    assert await world.store.put(revoked(principal, 5, reason="older")) == first
    assert await world.store.put(revoked(principal, 10, reason="same_time")) == first
    assert await world.store.get(principal) == first
    assert await world.store.put(later) == later
    assert await world.store.get(principal) == later


async def check_block_is_never_weakened(world: RevocationWorld) -> None:
    principal = new_principal()
    block, newer = blocked(principal), blocked(principal, 60)
    await world.store.put(block)
    assert await world.store.put(revoked(principal, 500)) == block
    assert await world.store.get(principal) == block
    assert await world.store.put(newer) == newer
    assert await world.store.put(block) == newer


async def check_block_keeps_the_later_revocation(world: RevocationWorld) -> None:
    principal = new_principal()
    await world.store.put(revoked(principal, 300))
    stored = await world.store.put(blocked(principal, 0))
    assert stored.blocking
    assert stored.revoked_at == at(300)
    assert await world.store.get(principal) == stored


async def check_lift(world: RevocationWorld) -> None:
    principal = new_principal()
    await world.store.put(revoked(principal))
    await _no_block(world.store, principal)
    await world.store.put(blocked(principal, 5))
    lifted = await world.store.lift(principal, lifted_by=ADMIN, lifted_at=at(50))
    assert not lifted.blocking
    assert (lifted.revoked_at, lifted.lifted_at, lifted.lifted_by) == (at(5), at(50), ADMIN)
    assert await world.store.get(principal) == lifted
    await _no_block(world.store, principal)
    again = blocked(principal, 60)
    assert await world.store.put(again) == again


# --------------------------------------------------------------------------- retention


async def check_entry_expires(world: RevocationWorld) -> None:
    principal = new_principal()
    entry = revoked(principal, 100)
    await world.store.put(entry)
    await world.elapse(principal, 0.5)
    assert await world.store.get(principal) == entry
    await world.elapse(principal, 0.6)
    assert await world.store.get(principal) is None
    await _no_block(world.store, principal)
    older = revoked(principal, 1)  # would lose against the expired entry if that still counted
    assert await world.store.put(older) == older
    assert await world.store.get(principal) == older


async def check_write_restarts_retention(world: RevocationWorld) -> None:
    principal = new_principal()
    await world.store.put(revoked(principal, 1))
    await world.elapse(principal, 0.6)
    later = revoked(principal, 2)
    await world.store.put(later)
    await world.elapse(principal, 0.6)
    assert await world.store.get(principal) == later
    await world.store.put(revoked(principal, 0))  # loses, so nothing is written
    await world.elapse(principal, 0.6)
    assert await world.store.get(principal) is None


async def check_block_never_expires(world: RevocationWorld) -> None:
    principal = new_principal()
    block = blocked(principal)
    await world.store.put(block)
    await world.elapse(principal, 3)
    assert await world.store.get(principal) == block


async def check_block_clears_the_expiry(world: RevocationWorld) -> None:
    """A retained entry turned into a block must not take its old expiry along."""
    principal = new_principal()
    await world.store.put(revoked(principal))
    block = blocked(principal, 5)
    await world.store.put(block)
    await world.elapse(principal, 3)
    assert await world.store.get(principal) == block


async def check_lift_restores_retention(world: RevocationWorld) -> None:
    principal = new_principal()
    await world.store.put(blocked(principal))
    await world.elapse(principal, 3)
    lifted = await world.store.lift(principal, lifted_by=ADMIN, lifted_at=at(50))
    await world.elapse(principal, 0.5)
    assert await world.store.get(principal) == lifted
    await world.elapse(principal, 0.6)
    assert await world.store.get(principal) is None


# --------------------------------------------------------------------------- concurrency


async def _put_until_written(store: RevocationStore, entry: RevocationEntry) -> None:
    for _ in range(500):
        try:
            await store.put(entry)
        except DependencyTransientError as exc:
            assert exc.reason == "revocation_store_conflict"
            await asyncio.sleep(0.002)
        else:
            return
    raise AssertionError("the entry stayed contended")


async def check_concurrent_puts_keep_the_latest(world: RevocationWorld) -> None:
    principal = new_principal()
    entries = [revoked(principal, n) for n in range(_WRITERS)]
    await asyncio.gather(*(_put_until_written(world.store, e) for e in entries))
    assert await world.store.get(principal) == entries[-1]


async def check_concurrent_block_survives(world: RevocationWorld) -> None:
    principal = new_principal()
    entries = [revoked(principal, n) for n in range(_WRITERS)]
    entries.insert(_WRITERS // 2, blocked(principal))
    await asyncio.gather(*(_put_until_written(world.store, e) for e in entries))
    stored = await world.store.get(principal)
    assert stored is not None
    assert stored.blocking


CHECKS: dict[str, Check] = {
    "unknown_is_none": check_unknown_is_none,
    "round_trip": check_round_trip,
    "principals_are_isolated": check_principals_are_isolated,
    "latest_revocation_wins": check_latest_revocation_wins,
    "block_is_never_weakened": check_block_is_never_weakened,
    "block_keeps_the_later_revocation": check_block_keeps_the_later_revocation,
    "lift": check_lift,
    "entry_expires": check_entry_expires,
    "write_restarts_retention": check_write_restarts_retention,
    "block_never_expires": check_block_never_expires,
    "block_clears_the_expiry": check_block_clears_the_expiry,
    "lift_restores_retention": check_lift_restores_retention,
    "concurrent_puts_keep_the_latest": check_concurrent_puts_keep_the_latest,
    "concurrent_block_survives": check_concurrent_block_survives,
}
