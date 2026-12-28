"""``OutboxStore`` and the projection ``CheckpointStore`` on PostgreSQL.

Ordering and the settle window are in ``neurosphere_adapters_postgres.dataplane.outbox``.
"""

from __future__ import annotations

from typing import Final

from neurosphere_adapters_postgres.collection import PgCollection
from neurosphere_adapters_postgres.dataplane.outbox import PgOutboxRows
from neurosphere_adapters_postgres.pool import PgDatabase
from neurosphere_core.platform.errors import AlreadyExistsError

from neurosphere_workers.projections.outbox.models import Cursor, OutboxEntry, StoredOutboxEntry
from neurosphere_workers.projections.outbox.stores_common import (
    DEFAULT_SETTLE_SECONDS,
    _checkpoint_id,  # pyright: ignore[reportPrivateUsage]
)

__all__ = ["PgCheckpointStore", "PgOutboxStore"]

_CHECKPOINTS: Final = "outbox-checkpoints"


class PgOutboxStore:
    def __init__(self, db: PgDatabase, *, settle_seconds: int = DEFAULT_SETTLE_SECONDS) -> None:
        self._rows = PgOutboxRows(db, settle_seconds=settle_seconds)

    async def append(self, entry: OutboxEntry) -> bool:
        return await self._rows.append(entry.model_dump(mode="json"))

    async def read_after(
        self, customer_id: str, after: Cursor | None, limit: int
    ) -> list[StoredOutboxEntry]:
        rows = await self._rows.read_after(
            customer_id, None if after is None else (after.ts, after.entry_id), limit
        )
        return [
            StoredOutboxEntry(entry=OutboxEntry.model_validate(row.document), ts=row.ts)
            for row in rows
        ]


class PgCheckpointStore:
    """One document per (sink, customer); ``advance`` locks it, so it never moves backwards."""

    def __init__(self, db: PgDatabase) -> None:
        self._rows = PgCollection(db, _CHECKPOINTS)

    async def get(self, sink: str, customer_id: str) -> Cursor | None:
        doc = await self._rows.get({"customer_id": customer_id}, _checkpoint_id(sink))
        if doc is None or doc.get("sink") != sink:
            return None
        return Cursor(int(doc["ts"]), str(doc["entry_id"]))

    async def advance(self, sink: str, customer_id: str, cursor: Cursor) -> None:
        partition = {"customer_id": customer_id}
        body = {
            "id": _checkpoint_id(sink),
            "customer_id": customer_id,
            "sink": sink,
            "ts": cursor.ts,
            "entry_id": cursor.entry_id,
        }
        try:
            await self._rows.insert(partition, body)
            return
        except AlreadyExistsError:
            pass
        async with self._rows.transaction(partition) as transaction:
            doc = await transaction.get_for_update(body["id"])
            if doc is None or Cursor(int(doc["ts"]), str(doc["entry_id"])) < cursor:
                await transaction.upsert(body)
