"""Outbox and checkpoint stores: protocols and in-memory twins (Cosmos classes: ``cosmos_stores``).

ORDERING (decision): entries are ordered by ``(ts, id)``, where ``ts`` is assigned by the STORE at
first insert (Cosmos ``_ts``, epoch seconds, server clock; in memory a monotonic counter) and
``id`` breaks ties. Rationale: Cosmos has no sequence generator, the emulator is not a faithful
change feed, and a client clock would race between workers. Known limit: ``_ts`` has one-second
resolution and commits are not strictly visible in ``_ts`` order, so a reader could pass an entry
that becomes visible late. Two mitigations: (1) ``CosmosOutboxStore`` hides entries younger than
``settle_seconds`` (default 5) from reads; (2) sinks MUST be idempotent by outbox entry id (the
event/ledger-change ids are deterministic), so an occasional replay is harmless. Checkpoints are
per (sink, customer_id) because the outbox partition key is ``/customer_id`` and every read is a
single-partition query.

Cosmos queries sort on ``_ts`` only (multi-field ORDER BY needs a composite index, which the vNext
emulator lacks); the id tie-break is applied client-side after whole ``_ts`` groups are fetched.
"""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any, Final, Protocol, runtime_checkable

from neurosphere_workers.projections.outbox.models import Cursor, OutboxEntry, StoredOutboxEntry
from neurosphere_workers.projections.outbox.stores_common import (  # noqa: F401
    _MAX_CHECKPOINT_ATTEMPTS,  # pyright: ignore[reportPrivateUsage]
    DEFAULT_SETTLE_SECONDS,
    _checkpoint_id,  # pyright: ignore[reportPrivateUsage]
)

if TYPE_CHECKING:
    from neurosphere_workers.projections.outbox.cosmos_stores import (  # noqa: F401
        CosmosCheckpointStore,
        CosmosOutboxStore,
    )

_MOVED: Final = frozenset({"CosmosOutboxStore", "CosmosCheckpointStore"})


@runtime_checkable
class OutboxStore(Protocol):
    async def append(self, entry: OutboxEntry) -> bool:
        """Create-if-absent by ``entry.id``. True if newly created, False if it already existed."""
        raise NotImplementedError

    async def read_after(
        self, customer_id: str, after: Cursor | None, limit: int
    ) -> list[StoredOutboxEntry]:
        """Up to ``limit`` entries strictly after ``after`` in ``(ts, id)`` order."""
        raise NotImplementedError


@runtime_checkable
class CheckpointStore(Protocol):
    async def get(self, sink: str, customer_id: str) -> Cursor | None:
        raise NotImplementedError

    async def advance(self, sink: str, customer_id: str, cursor: Cursor) -> None:
        """Monotonic: a cursor not beyond the stored one is ignored."""
        raise NotImplementedError


class InMemoryOutboxStore:
    def __init__(self) -> None:
        self._items: dict[tuple[str, str], StoredOutboxEntry] = {}
        self._counter = 0
        self.append_calls = 0

    async def append(self, entry: OutboxEntry) -> bool:
        self.append_calls += 1
        slot = (entry.customer_id, entry.id)
        if slot in self._items:
            return False
        self._counter += 1
        self._items[slot] = StoredOutboxEntry(entry=entry, ts=self._counter)
        return True

    async def read_after(
        self, customer_id: str, after: Cursor | None, limit: int
    ) -> list[StoredOutboxEntry]:
        mine = sorted(
            (s for (cust, _), s in self._items.items() if cust == customer_id),
            key=lambda s: s.cursor,
        )
        return [s for s in mine if after is None or s.cursor > after][:limit]

    def entries(self, customer_id: str) -> list[OutboxEntry]:
        return [
            s.entry
            for s in sorted(self._items.values(), key=lambda s: s.cursor)
            if s.entry.customer_id == customer_id
        ]


class InMemoryCheckpointStore:
    def __init__(self) -> None:
        self._cursors: dict[tuple[str, str], Cursor] = {}

    async def get(self, sink: str, customer_id: str) -> Cursor | None:
        return self._cursors.get((sink, customer_id))

    async def advance(self, sink: str, customer_id: str, cursor: Cursor) -> None:
        current = self._cursors.get((sink, customer_id))
        if current is None or cursor > current:
            self._cursors[(sink, customer_id)] = cursor


def __getattr__(name: str) -> Any:
    """PEP 562 shim: the moved Cosmos classes load on first access (PRP-88 item 5)."""
    if name in _MOVED:
        return getattr(
            importlib.import_module("neurosphere_workers.projections.outbox.cosmos_stores"), name
        )
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
