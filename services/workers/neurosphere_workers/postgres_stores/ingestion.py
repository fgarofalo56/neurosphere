"""Accepted markers and watermarks of the ingestion pipeline on PostgreSQL.

The documents and their ids are those of ``ingestion.cosmos_stores``.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from neurosphere_adapters_postgres.collection import PgCollection
from neurosphere_adapters_postgres.pool import PgDatabase
from neurosphere_core.platform.errors import AlreadyExistsError

from neurosphere_workers.ingestion.models import EventKey, format_timestamp, parse_timestamp

__all__ = ["PgAcceptedMarkerStore", "PgWatermarkStore"]


def _watermark_id(source_id: str) -> str:
    # As ``cosmos_stores`` (a test pins them equal): document ids may not contain '/'.
    return "wm-" + hashlib.sha256(source_id.encode()).hexdigest()[:40]


class PgAcceptedMarkerStore:
    def __init__(self, db: PgDatabase, *, clock: Callable[[], datetime] | None = None) -> None:
        self._rows = PgCollection(db, "ingestion-accepted")
        self._clock = clock or (lambda: datetime.now(UTC))

    async def is_accepted(self, key: EventKey) -> bool:
        return await self._rows.get({"customer_id": key.customer_id}, key.doc_id) is not None

    async def mark_accepted(self, key: EventKey) -> bool:
        body = {
            "id": key.doc_id,
            "customer_id": key.customer_id,
            "source_id": key.source_id,
            "event_id": key.event_id,
            "accepted_at": format_timestamp(self._clock()),
        }
        try:
            await self._rows.insert({"customer_id": key.customer_id}, body)
        except AlreadyExistsError:
            return False
        return True


class PgWatermarkStore:
    """One document per (customer, source); the row lock makes ``advance`` monotonic."""

    def __init__(self, db: PgDatabase) -> None:
        self._rows = PgCollection(db, "ingestion-watermarks")

    async def get(self, customer_id: str, source_id: str) -> datetime | None:
        doc = await self._rows.get({"customer_id": customer_id}, _watermark_id(source_id))
        return None if doc is None else parse_timestamp(doc["max_event_time"])

    async def advance(self, customer_id: str, source_id: str, event_time: datetime) -> datetime:
        partition = {"customer_id": customer_id}
        body: dict[str, Any] = {
            "id": _watermark_id(source_id),
            "customer_id": customer_id,
            "source_id": source_id,
            "max_event_time": format_timestamp(event_time),
        }
        try:
            await self._rows.insert(partition, body)
            return event_time
        except AlreadyExistsError:
            pass
        async with self._rows.transaction(partition) as transaction:
            doc = await transaction.get_for_update(body["id"])
            if doc is not None:
                current = parse_timestamp(doc["max_event_time"])
                if current >= event_time:
                    return current
            await transaction.upsert(body)
        return event_time
