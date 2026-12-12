"""Shared ``AuditStore`` checks (PRP-89 item 4), run on the in-memory twin, PostgreSQL and Cosmos.

Every check takes a store and uses chain ids of its own, so several checks may share a database.
``KNOWN_MEMORY_DIFFERENCES`` names the checks on which the in-memory twin differs from the two
database stores.
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import sys
import traceback
import uuid
from collections.abc import Awaitable, Callable, Mapping
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from neurosphere_core.audit import (
    AuditRepository,
    AuditStore,
    SequenceTakenError,
    StoredTail,
    TailConflictError,
    TailPointer,
)
from neurosphere_core.audit.repository import ChainLocks

Check = Callable[[AuditStore], Awaitable[None]]

_HELPERS = Path(__file__).resolve().parents[3] / "packages/core/tests/audit/audit_helpers.py"


def _load_helpers() -> ModuleType:
    name = "conformance_audit_core_helpers"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, _HELPERS)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


helpers: Any = _load_helpers()


def failing_code(caught: pytest.ExceptionInfo[BaseException]) -> tuple[str, str]:
    """Where a check failed: the function, and the failing line of this file with the next one."""
    frames = [f for f in traceback.extract_tb(caught.tb) if Path(f.filename) == Path(__file__)]
    assert frames
    line = frames[-1].lineno
    assert line is not None
    source = Path(__file__).read_text(encoding="utf-8").splitlines()
    return frames[-1].name, " ".join(text.strip() for text in source[line - 1 : line + 1])


def new_chain() -> str:
    return f"conf.{uuid.uuid4().hex[:16]}"


def document(chain_id: str, sequence: int, **fields: Any) -> dict[str, Any]:
    return {"chain_id": chain_id, "sequence": sequence, **fields}


def pointer(chain_id: str, sequence: int, mark: str = "a") -> TailPointer:
    return TailPointer(chain_id=chain_id, sequence=sequence, record_hash=f"sha256:{mark * 64}")


def repository(store: AuditStore, **options: Any) -> AuditRepository:
    """A repository that stands for its own process: it shares no chain lock with another."""
    options.setdefault("locks", ChainLocks())
    return AuditRepository(store, **options)


async def stored_tail(store: AuditStore, chain_id: str) -> StoredTail:
    found = await store.read_tail(chain_id)
    assert found is not None
    return found


# --------------------------------------------------------------------------- records


async def check_documents_round_trip(store: AuditStore) -> None:
    """Exactly the fields that were written come back: no storage field is added."""
    chain = new_chain()
    body = document(
        chain,
        0,
        text='Grüße, 監査, \U0001f512, "quoted" \\ /',
        nested={"list": [1, None, True, {"deep": "é"}], "empty": {}},
        number=1.5,
        integer=9007199254740991,
        nothing=None,
    )
    await store.create_record(chain, 0, body)
    assert await store.read_record(chain, 0) == body
    assert await store.query_range(chain, 0, 1) == [body]


async def check_key_order_survives(store: AuditStore) -> None:
    chain = new_chain()
    body = {"zeta": 1, "sequence": 0, "alpha": {"z": 1, "a": 2, "bb": 3}, "chain_id": chain, "m": 1}
    await store.create_record(chain, 0, body)
    assert json.dumps(await store.read_record(chain, 0)) == json.dumps(body)
    assert json.dumps(await store.query_range(chain, 0, 1)) == json.dumps([body])


async def check_nul_survives(store: AuditStore) -> None:
    chain = new_chain()
    body = document(chain, 0, note="before" + chr(0) + "after")
    await store.create_record(chain, 0, body)
    assert await store.read_record(chain, 0) == body
    assert await store.query_range(chain, 0, 1) == [body]


async def check_create_only(store: AuditStore) -> None:
    chain = new_chain()
    first = document(chain, 3, note="first")
    await store.create_record(chain, 3, first)
    for note in ("first", "second"):
        with pytest.raises(SequenceTakenError):
            await store.create_record(chain, 3, document(chain, 3, note=note))
    assert await store.read_record(chain, 3) == first


async def check_one_winner_per_sequence(store: AuditStore) -> None:
    chain = new_chain()

    async def write(writer: int) -> int | None:
        try:
            await store.create_record(chain, 0, document(chain, 0, writer=writer))
        except SequenceTakenError:
            return None
        return writer

    winners = [w for w in await asyncio.gather(*(write(n) for n in range(10))) if w is not None]
    assert len(winners) == 1
    assert await store.query_range(chain, 0, 10) == [document(chain, 0, writer=winners[0])]


async def check_mismatched_slot_is_refused(store: AuditStore) -> None:
    chain, other = new_chain(), new_chain()
    wrong: tuple[Mapping[str, Any], ...] = (
        document(other, 0),
        document(chain, 1),
        {"chain_id": chain},
        {"sequence": 0},
    )
    for body in wrong:
        with pytest.raises(ValueError, match="do not match"):
            await store.create_record(chain, 0, body)
    assert await store.query_range(chain, 0, 10) == []
    assert await store.query_range(other, 0, 10) == []


async def check_negative_sequence_is_refused(store: AuditStore) -> None:
    chain = new_chain()
    with pytest.raises(ValueError, match="sequence"):
        await store.create_record(chain, -1, document(chain, -1))
    with pytest.raises(ValueError, match="sequence"):
        await store.read_record(chain, -1)


async def check_range_is_sorted_and_half_open(store: AuditStore) -> None:
    chain = new_chain()
    for sequence in (11, 2, 100, 0, 9, 1, 10):
        await store.create_record(chain, sequence, document(chain, sequence))

    async def found(start: int, stop: int) -> list[int]:
        return [d["sequence"] for d in await store.query_range(chain, start, stop)]

    assert await found(0, 1000) == [0, 1, 2, 9, 10, 11, 100]
    assert await found(2, 11) == [2, 9, 10]
    assert await found(3, 9) == []
    assert await found(5, 5) == []


async def check_chains_are_isolated(store: AuditStore) -> None:
    chain = new_chain()
    other = f"{chain}.x"  # shares the prefix
    await store.create_record(chain, 0, document(chain, 0, owner="a"))
    await store.create_record(other, 0, document(other, 0, owner="b"))
    await store.create_record(other, 1, document(other, 1, owner="b"))
    await store.write_tail(pointer(other, 1), if_match=None)
    assert await store.query_range(chain, 0, 100) == [document(chain, 0, owner="a")]
    assert await store.read_record(chain, 1) is None
    assert await store.read_tail(chain) is None
    assert [d["owner"] for d in await store.query_range(other, 0, 100)] == ["b", "b"]


async def check_absent_chain_is_empty(store: AuditStore) -> None:
    chain = new_chain()
    assert await store.read_tail(chain) is None
    assert await store.read_record(chain, 0) is None
    assert await store.query_range(chain, 0, 500) == []


# --------------------------------------------------------------------------- tail


async def check_tail_compare_and_swap(store: AuditStore) -> None:
    """Create once, then replace only under the current etag. Every write gives a new etag."""
    chain = new_chain()
    await store.write_tail(pointer(chain, 0), if_match=None)
    first = await stored_tail(store, chain)
    assert first.tail == pointer(chain, 0)
    with pytest.raises(TailConflictError):
        await store.write_tail(pointer(chain, 5), if_match=None)

    await store.write_tail(pointer(chain, 1), if_match=first.etag)
    second = await stored_tail(store, chain)
    assert second.tail == pointer(chain, 1)
    for etag in (first.etag, '"unknown"'):
        with pytest.raises(TailConflictError):
            await store.write_tail(pointer(chain, 5), if_match=etag)
    assert await stored_tail(store, chain) == second

    await store.write_tail(pointer(chain, 1), if_match=second.etag)  # the same content
    third = await stored_tail(store, chain)
    assert len({first.etag, second.etag, third.etag}) == 3


async def check_one_winner_per_tail_etag(store: AuditStore) -> None:
    chain = new_chain()
    await store.write_tail(pointer(chain, 0), if_match=None)
    etag = (await stored_tail(store, chain)).etag

    async def move(sequence: int) -> int | None:
        try:
            await store.write_tail(pointer(chain, sequence), if_match=etag)
        except TailConflictError:
            return None
        return sequence

    moved = [s for s in await asyncio.gather(*(move(n) for n in range(1, 11))) if s is not None]
    assert len(moved) == 1
    assert (await stored_tail(store, chain)).tail.sequence == moved[0]


async def check_missing_tail_is_never_created_by_a_replace(store: AuditStore) -> None:
    """The error type differs per store; each store's own test file pins it."""
    chain = new_chain()
    refused = False
    try:
        await store.write_tail(pointer(chain, 4), if_match='"unknown"')
    except Exception:
        refused = True
    assert refused
    assert await store.read_tail(chain) is None


# --------------------------------------------------------------------------- the chain


async def check_chain_verifies_from_storage(store: AuditStore) -> None:
    chain = new_chain()
    repo = repository(store)
    written = [await repo.append(chain, draft) for draft in helpers.mixed_drafts(12)]
    assert [r.sequence for r in written] == list(range(12))
    read = await repo.read_range(chain, limit=500)
    assert [r.model_dump() for r in read] == [r.model_dump() for r in written]
    result = await repo.verify(chain, page_size=5)
    assert (result.ok, result.records_checked) == (True, 12)


async def check_concurrent_appends_leave_no_gap(store: AuditStore) -> None:
    """Writers without a common lock: only the store decides who gets a sequence."""
    chain = new_chain()
    writers = [repository(store, max_attempts=500) for _ in range(6)]
    drafts = helpers.mixed_drafts(18)
    records = await asyncio.gather(
        *(w.append(chain, d) for w, d in zip(writers * 3, drafts, strict=True))
    )
    assert sorted(r.sequence for r in records) == list(range(18))
    result = await writers[0].verify(chain)
    assert (result.ok, result.records_checked) == (True, 18)


async def check_lagging_tail_is_repaired(store: AuditStore) -> None:
    """A writer that stopped between the record and the tail blocks nobody."""
    chain = new_chain()
    repo = repository(store)
    await repo.append(chain, helpers.mixed_drafts(1)[0])
    lagging = await stored_tail(store, chain)
    crashed = TailNeverMoves(store)
    await repository(crashed).append(chain, helpers.mixed_drafts(2)[1])
    assert (await stored_tail(store, chain)) == lagging
    record = await repo.append(chain, helpers.mixed_drafts(3)[2])
    assert record.sequence == 2
    result = await repo.verify(chain)
    assert (result.ok, result.records_checked) == (True, 3)


class TailNeverMoves:
    """Delegates to ``store`` and loses every tail write."""

    def __init__(self, store: AuditStore) -> None:
        self._store = store
        self.read_tail = store.read_tail
        self.create_record = store.create_record
        self.read_record = store.read_record
        self.query_range = store.query_range

    async def write_tail(self, tail: TailPointer, *, if_match: str | None) -> None:
        return None


CHECKS: dict[str, Check] = {
    "documents_round_trip": check_documents_round_trip,
    "key_order_survives": check_key_order_survives,
    "nul_survives": check_nul_survives,
    "create_only": check_create_only,
    "one_winner_per_sequence": check_one_winner_per_sequence,
    "mismatched_slot_is_refused": check_mismatched_slot_is_refused,
    "negative_sequence_is_refused": check_negative_sequence_is_refused,
    "range_is_sorted_and_half_open": check_range_is_sorted_and_half_open,
    "chains_are_isolated": check_chains_are_isolated,
    "absent_chain_is_empty": check_absent_chain_is_empty,
    "tail_compare_and_swap": check_tail_compare_and_swap,
    "one_winner_per_tail_etag": check_one_winner_per_tail_etag,
    "missing_tail_is_never_created_by_a_replace": (
        check_missing_tail_is_never_created_by_a_replace
    ),
    "chain_verifies_from_storage": check_chain_verifies_from_storage,
    "concurrent_appends_leave_no_gap": check_concurrent_appends_leave_no_gap,
    "lagging_tail_is_repaired": check_lagging_tail_is_repaired,
}

#: ``InMemoryAuditStore.create_record`` does not compare the document with the slot.
KNOWN_MEMORY_DIFFERENCES = frozenset({"mismatched_slot_is_refused"})
