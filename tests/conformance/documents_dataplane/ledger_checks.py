"""Checks every ``LedgerStore`` must pass. ``world`` is the store."""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from neurosphere_core.ledger.models import AllocationRecord, LedgerEntry
from neurosphere_core.ledger.service import StoreLedgerReader
from neurosphere_core.ledger.store import InMemoryLedgerStore
from neurosphere_core.ledger.totals import TimeWindow

T0 = datetime(2026, 10, 1, 12, 0, tzinfo=UTC)
WINDOW = TimeWindow(T0, T0 + timedelta(days=1))


def _customer() -> str:
    return f"c{uuid.uuid4().hex[:12]}"


def entry(
    customer: str,
    entry_id: str = "e-1",
    *,
    at: datetime = T0,
    amount: str | None = "1.5",
    currency: str = "USD",
    request: str = "req-1",
) -> LedgerEntry:
    return LedgerEntry(
        id=entry_id,
        customer_id=customer,
        request_id=request,
        cost_category="model_inference",
        cloud="commercial",
        source_id="src-1",
        domain_id="dom-a",
        occurred_at=at,
        observed_at=at,
        observations=[],
        sources=[],
        authoritative_amount=amount,  # type: ignore[arg-type]
        authoritative_currency=currency if amount is not None else None,
        estimated_amount=amount,  # type: ignore[arg-type]
        estimated_currency=currency if amount is not None else None,
    )


def allocation(customer: str, record_id: str = "a-1") -> AllocationRecord:
    return AllocationRecord(
        id=record_id,
        customer_id=customer,
        granularity="vendor_period",
        observation_doc_id="d" * 64,
        observation_kind="billing",
        kind="invoiced",
        amount="2",  # type: ignore[arg-type]
        currency="USD",
        observed_at=T0,
        cloud="commercial",
        source_id="src-1",
    ).with_hash()


async def check_create_is_first_write_wins(store: Any) -> None:
    customer = _customer()
    done1 = await store.write_entry(entry(customer), None)
    assert done1 is True
    done2 = await store.write_entry(entry(customer, amount="9"), None)
    assert done2 is False
    found = await store.read_entry(customer, "e-1")
    assert found.entry == entry(customer)


async def check_concurrent_creates_have_one_winner(store: Any) -> None:
    customer = _customer()
    results = await asyncio.gather(*(store.write_entry(entry(customer), None) for _ in range(8)))
    assert results.count(True) == 1


async def check_version_guards_the_replace(store: Any) -> None:
    customer = _customer()
    await store.write_entry(entry(customer), None)
    first = (await store.read_entry(customer, "e-1")).version
    done3 = await store.write_entry(entry(customer, amount="2"), first)
    assert done3 is True
    second = await store.read_entry(customer, "e-1")
    assert second.version != first
    for stale in (first, "no-such-version", ""):
        done7 = await store.write_entry(entry(customer, amount="3"), stale)
        assert done7 is False
    assert (await store.read_entry(customer, "e-1")).entry == entry(customer, amount="2")
    done4 = await store.write_entry(entry(customer, "missing"), second.version)
    assert done4 is False


async def check_concurrent_replaces_have_one_winner(store: Any) -> None:
    customer = _customer()
    await store.write_entry(entry(customer), None)
    version = (await store.read_entry(customer, "e-1")).version
    results = await asyncio.gather(
        *(store.write_entry(entry(customer, amount=str(n)), version) for n in range(2, 10))
    )
    assert results.count(True) == 1


async def check_window_is_half_open(store: Any) -> None:
    customer = _customer()
    moments = {
        "before": T0 - timedelta(microseconds=1),
        "start": T0,
        "inside": T0 + timedelta(hours=3),
        "end": WINDOW.end,
    }
    for name, at in moments.items():
        done8 = await store.write_entry(entry(customer, name, at=at), None)
        assert done8
    found = await store.list_entries(customer, WINDOW)
    assert sorted(e.id for e in found) == ["inside", "start"]


async def check_customers_never_see_each_other(store: Any) -> None:
    one, two = _customer(), _customer()
    await store.write_entry(entry(one), None)
    await store.put_allocation(allocation(one))
    assert await store.read_entry(two, "e-1") is None
    assert await store.list_entries(two, WINDOW) == []
    assert await store.list_allocations(two) == []
    done5 = await store.write_entry(entry(two, amount="7"), None)
    assert done5 is True
    version = (await store.read_entry(two, "e-1")).version
    done6 = await store.write_entry(entry(two, amount="8"), version)
    assert done6 is True
    assert (await store.read_entry(one, "e-1")).entry == entry(one)


async def check_allocations_are_idempotent_and_not_entries(store: Any) -> None:
    customer = _customer()
    for _ in range(3):
        await store.put_allocation(allocation(customer))
    assert await store.list_allocations(customer) == [allocation(customer)]
    assert await store.read_entry(customer, "a-1") is None
    assert await store.list_entries(customer, WINDOW) == []


async def check_long_lists_are_complete(store: Any) -> None:
    customer = _customer()
    ids = [f"e-{n:03d}" for n in range(25)]
    for name in ids:
        await store.write_entry(entry(customer, name), None)
    assert sorted(e.id for e in await store.list_entries(customer, WINDOW)) == ids


async def check_totals_equal_the_in_memory_reader(store: Any) -> None:
    customer = _customer()
    oracle = InMemoryLedgerStore()
    rows = [
        entry(customer, "e-1", amount="1.000000000001", currency="USD", request="r1"),
        entry(customer, "e-2", amount="2.5", currency="EUR", request="r2"),
        entry(customer, "e-3", amount=None, request="r3"),
        entry(customer, "e-4", amount="3", currency="USD", request="r4"),
    ]
    for row in rows:
        await store.write_entry(row, None)
        await oracle.write_entry(row, None)
    mine = await StoreLedgerReader(store).totals(customer, WINDOW)
    theirs = await StoreLedgerReader(oracle).totals(customer, WINDOW)
    assert mine == theirs


CHECKS = {
    name.removeprefix("check_"): check
    for name, check in list(globals().items())
    if name.startswith("check_")
}
