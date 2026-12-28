"""The runtime ``CheckpointStore`` of the supervised roles on PostgreSQL.

Shares ``outbox_checkpoints`` with the sink checkpoints; the ``rt-`` id prefix and ``kind`` keep
them apart. Last write wins.
"""

from __future__ import annotations

from typing import Final

from neurosphere_adapters_postgres.collection import PgCollection
from neurosphere_adapters_postgres.pool import PgDatabase

from neurosphere_workers.runtime.checkpoint_common import (
    _runtime_checkpoint_id,  # pyright: ignore[reportPrivateUsage]
)

__all__ = ["PgRuntimeCheckpointStore"]

_KIND: Final = "runtime_checkpoint"


class PgRuntimeCheckpointStore:
    def __init__(self, db: PgDatabase, *, customer_id: str) -> None:
        self._rows = PgCollection(db, "outbox-checkpoints")
        self._customer = customer_id

    async def get(self, partition_key: str) -> str | None:
        doc = await self._rows.get(
            {"customer_id": self._customer}, _runtime_checkpoint_id(partition_key)
        )
        if doc is None or doc.get("kind") != _KIND:
            return None
        return str(doc["checkpoint"])

    async def commit(self, partition_key: str, checkpoint: str) -> None:
        body = {
            "id": _runtime_checkpoint_id(partition_key),
            "customer_id": self._customer,
            "kind": _KIND,
            "worker": partition_key,
            "checkpoint": checkpoint,
        }
        await self._rows.upsert({"customer_id": self._customer}, body)
