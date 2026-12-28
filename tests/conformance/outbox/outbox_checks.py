"""Checks every outbox store, projection checkpoint store and runtime checkpoint store must pass.

``world`` is ``(outbox, checkpoints, runtime)``: ``runtime(customer)`` builds the runtime
checkpoint store of one customer. The outbox must show an entry as soon as it is committed (no
settle window); the window itself is tested against the database.
"""

from __future__ import annotations

import asyncio
import uuid
from typing import Any

from neurosphere_workers.projections.outbox.models import Cursor, OutboxEntry
from neurosphere_workers.projections.outbox.reader import OutboxReader


def _customer() -> str:
    return f"c{uuid.uuid4().hex[:12]}"


def entry(customer: str, entry_id: str) -> OutboxEntry:
    return OutboxEntry(
        id=entry_id, customer_id=customer, kind="event", ref_id=entry_id, entity="event"
    )


async def drain(outbox: Any, customer: str, page: int = 7) -> list[Any]:
    seen: list[Any] = []
    cursor = None
    while True:
        found = await outbox.read_after(customer, cursor, page)
        if not found:
            return seen
        assert len(found) <= page
        assert len(seen) < 10_000, "the reader repeats entries"
        seen += found
        cursor = found[-1].cursor


async def check_append_is_create_if_absent(world: Any) -> None:
    outbox, _, _ = world
    customer = _customer()
    done1 = await outbox.append(entry(customer, "a"))
    assert done1 is True
    done2 = await outbox.append(entry(customer, "a"))
    assert done2 is False
    results = await asyncio.gather(*(outbox.append(entry(customer, "b")) for _ in range(8)))
    assert results.count(True) == 1
    assert [s.entry.id for s in await drain(outbox, customer)] == ["a", "b"]


async def check_pages_never_skip_or_repeat(world: Any) -> None:
    outbox, _, _ = world
    customer = _customer()

    async def writer(n: int) -> None:
        for i in range(30):
            await outbox.append(entry(customer, f"w{n}-{i:02d}"))

    await asyncio.gather(*(writer(n) for n in range(4)))
    seen = await drain(outbox, customer)
    assert len(seen) == 120
    assert len({s.entry.id for s in seen}) == 120
    cursors = [s.cursor for s in seen]
    assert cursors == sorted(cursors)
    assert await outbox.read_after(customer, cursors[-1], 10) == []


async def check_outbox_is_per_customer(world: Any) -> None:
    outbox, _, _ = world
    one, two = _customer(), _customer()
    done3 = await outbox.append(entry(one, "same-id"))
    assert done3
    assert await outbox.read_after(two, None, 10) == []
    done4 = await outbox.append(entry(two, "same-id"))
    assert done4
    assert len(await outbox.read_after(one, None, 10)) == 1


async def check_checkpoint_never_moves_backwards(world: Any) -> None:
    _, checkpoints, _ = world
    customer = _customer()
    assert await checkpoints.get("catalog", customer) is None
    cursors = [
        Cursor(ts, name)
        for ts, name in (
            (3, "c"),
            (9, "a"),
            (1, "z"),
            (9, "b"),
            (4, "d"),
            (8, "e"),
            (9, "B"),
            (2, "f"),
        )
    ]
    await asyncio.gather(*(checkpoints.advance("catalog", customer, c) for c in cursors))
    assert await checkpoints.get("catalog", customer) == max(cursors) == Cursor(9, "b")
    await checkpoints.advance("catalog", customer, Cursor(9, "a"))
    assert await checkpoints.get("catalog", customer) == Cursor(9, "b")
    assert await checkpoints.get("aggregates", customer) is None
    assert await checkpoints.get("catalog", _customer()) is None


async def check_runtime_checkpoint_is_last_write_wins(world: Any) -> None:
    _, checkpoints, runtime = world
    customer = _customer()
    store = runtime(customer)
    assert await store.get("catalog") is None
    await store.commit("catalog", "9")
    await store.commit("catalog", "1")
    assert await runtime(customer).get("catalog") == "1"  # survives a new instance
    assert await runtime(_customer()).get("catalog") is None
    # A sink checkpoint of the same name is another document.
    assert await checkpoints.get("catalog", customer) is None
    await checkpoints.advance("catalog", customer, Cursor(1, "a"))
    assert await store.get("catalog") == "1"


async def check_the_reader_drains_and_resumes(world: Any) -> None:
    outbox, checkpoints, _ = world
    customer = _customer()
    reader = OutboxReader(outbox, checkpoints, batch_size=3)
    for i in range(8):
        await outbox.append(entry(customer, f"e{i}"))
    seen: list[str] = []
    failing = {"e5"}

    async def handle(found: OutboxEntry) -> None:
        if found.id in failing:
            raise RuntimeError("sink down")
        seen.append(found.id)

    first = await reader.drain("catalog", customer, handle)
    assert not first.ok and seen == ["e0", "e1", "e2", "e3", "e4"]
    failing.clear()
    assert (await reader.drain("catalog", customer, handle)).ok
    assert seen == [f"e{i}" for i in range(8)]


CHECKS = {
    name.removeprefix("check_"): check
    for name, check in list(globals().items())
    if name.startswith("check_")
}
