"""Cosmos outbox and checkpoint stores (PRP-88 item 5 split from ``stores``; container injected).

See ``stores`` for the ordering decision these classes implement.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from azure.core import MatchConditions
from azure.cosmos.exceptions import (
    CosmosAccessConditionFailedError,
    CosmosResourceExistsError,
    CosmosResourceNotFoundError,
)
from neurosphere_core.clients import translating
from neurosphere_core.errors import DependencyTransientError

from neurosphere_workers.projections.outbox.models import Cursor, OutboxEntry, StoredOutboxEntry
from neurosphere_workers.projections.outbox.stores_common import (
    _MAX_CHECKPOINT_ATTEMPTS,  # pyright: ignore[reportPrivateUsage]
    DEFAULT_SETTLE_SECONDS,
    _checkpoint_id,  # pyright: ignore[reportPrivateUsage]
)

__all__ = ["CosmosCheckpointStore", "CosmosOutboxStore"]


class CosmosOutboxStore:
    def __init__(
        self,
        container: Any,
        *,
        settle_seconds: int = DEFAULT_SETTLE_SECONDS,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._container = container
        self._settle = settle_seconds
        self._clock = clock or (lambda: datetime.now(UTC))

    async def append(self, entry: OutboxEntry) -> bool:
        with translating():
            try:
                await self._container.create_item(body=entry.model_dump(mode="json"))
            except CosmosResourceExistsError:
                return False
        return True

    async def read_after(
        self, customer_id: str, after: Cursor | None, limit: int
    ) -> list[StoredOutboxEntry]:
        max_ts = int(self._clock().timestamp()) - self._settle
        query = (
            "SELECT * FROM c WHERE c.customer_id = @customer AND c._ts >= @ts AND c._ts <= @max "
            "ORDER BY c._ts"
        )
        parameters = [
            {"name": "@customer", "value": customer_id},
            {"name": "@ts", "value": 0 if after is None else after.ts},
            {"name": "@max", "value": max_ts},
        ]
        collected: list[StoredOutboxEntry] = []
        with translating():
            async for doc in self._container.query_items(
                query=query, parameters=parameters, partition_key=customer_id
            ):
                ts = int(doc["_ts"])
                # Whole _ts groups only: stop at the first new group once we have enough
                # entries beyond the cursor.
                if len(collected) >= limit and ts != collected[-1].ts:
                    break
                body = {k: v for k, v in doc.items() if not k.startswith("_")}
                stored = StoredOutboxEntry(entry=OutboxEntry.model_validate(body), ts=ts)
                if after is None or stored.cursor > after:
                    collected.append(stored)
        collected.sort(key=lambda s: s.cursor)
        return collected[:limit]


class CosmosCheckpointStore:
    def __init__(self, container: Any) -> None:
        self._container = container

    async def get(self, sink: str, customer_id: str) -> Cursor | None:
        with translating():
            try:
                doc = await self._container.read_item(
                    item=_checkpoint_id(sink), partition_key=customer_id
                )
            except CosmosResourceNotFoundError:
                return None
        return Cursor(int(doc["ts"]), str(doc["entry_id"]))

    async def advance(self, sink: str, customer_id: str, cursor: Cursor) -> None:
        doc_id = _checkpoint_id(sink)
        body = {
            "id": doc_id,
            "customer_id": customer_id,
            "sink": sink,
            "ts": cursor.ts,
            "entry_id": cursor.entry_id,
        }
        with translating():
            for _ in range(_MAX_CHECKPOINT_ATTEMPTS):
                try:
                    doc = await self._container.read_item(item=doc_id, partition_key=customer_id)
                except CosmosResourceNotFoundError:
                    try:
                        await self._container.create_item(body=body)
                    except CosmosResourceExistsError:
                        continue
                    return
                if Cursor(int(doc["ts"]), str(doc["entry_id"])) >= cursor:
                    return
                try:
                    await self._container.replace_item(
                        item=doc_id,
                        body=body,
                        etag=doc["_etag"],
                        match_condition=MatchConditions.IfNotModified,
                    )
                except CosmosAccessConditionFailedError:
                    continue
                return
        raise DependencyTransientError(
            "outbox checkpoint contention", reason="checkpoint_contention"
        )
