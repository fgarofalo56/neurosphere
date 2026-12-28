"""The rows of the ``outbox`` table: append once, read in ``(ts, id)`` order.

The models are the workers', which this package must not import: rows go in and out as documents,
and ``neurosphere_workers.postgres_stores.outbox`` turns them into ``OutboxStore``.

**Ordering.** ``ts`` is whole epoch seconds of the DATABASE clock at insert, kept in the document
under ``ns_ts`` (index ``outbox_ts_idx``, migration 0005). Entries of one customer are read
strictly after a ``(ts, id)`` pair, ids compared in code point order.

**Settle window.** A read returns only entries with ``ts <= now - settle``. A writer's transaction
runs under ``transaction_timeout`` (PostgreSQL 17 and later) one second shorter than the window,
which bounds everything it does before ``COMMIT``: statements and the pauses between them added
together. The statement and idle timeouts alone apply to each on its own, so their sum could
pass the window. Not bounded: the commit itself (the WAL flush and any synchronous replica). A
commit stalled for longer than the remaining margin can still land behind a reader.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any, Final

from neurosphere_core.errors import InvalidSchemaError

from neurosphere_adapters_postgres.collection import new_etag
from neurosphere_adapters_postgres.pool import PgConnection, PgDatabase

__all__ = ["TS_FIELD", "OutboxRow", "PgOutboxRows"]

TS_FIELD: Final = "ns_ts"

_INSERT: Final = (
    'INSERT INTO "outbox" ("customer_id", "id", "doc", "etag", "expires_at")'
    " VALUES ($1, $2, $3::jsonb || jsonb_build_object('ns_ts',"
    " floor(extract(epoch FROM clock_timestamp()))::bigint), $4, NULL)"
    ' ON CONFLICT ("customer_id", "id") DO NOTHING RETURNING 1'
)
#: ``$4``: the settle window in seconds. Row comparison, so equal ``ts`` page by id.
_READ: Final = (
    'SELECT "doc", (("doc" ->> \'ns_ts\')::bigint) AS "ts" FROM "outbox"'
    ' WHERE "customer_id" = $1'
    ' AND (("doc" ->> \'ns_ts\')::bigint, "id" COLLATE "C") > ($2::bigint, $3::text)'
    " AND (\"doc\" ->> 'ns_ts')::bigint"
    " <= floor(extract(epoch FROM statement_timestamp()))::bigint - $4::bigint"
    ' ORDER BY ("doc" ->> \'ns_ts\')::bigint, "id" COLLATE "C" LIMIT $5::bigint'
)


@dataclass(frozen=True, slots=True)
class OutboxRow:
    ts: int
    document: dict[str, Any]


def _text(value: object, what: str) -> str:
    if not isinstance(value, str) or not value or "\0" in value:
        raise InvalidSchemaError(f"{what} must be a non-empty string", reason="outbox_invalid")
    return value


class PgOutboxRows:
    def __init__(self, db: PgDatabase, *, settle_seconds: int) -> None:
        if settle_seconds < 0:
            raise ValueError("settle_seconds must not be negative")
        self._db = db
        self._settle = settle_seconds

    @property
    def writer_timeout_ms(self) -> int | None:
        """``None`` without a settle window (tests): there is then nothing to protect."""
        if self._settle == 0:
            return None
        return max(self._settle - 1, 1) * 1000

    @asynccontextmanager
    async def writer(self) -> AsyncIterator[PgConnection]:
        """One write transaction under the timeouts the settle window relies on."""
        async with self._db.connection() as connection, connection.transaction():
            timeout = self.writer_timeout_ms
            if timeout is not None:
                await connection.execute(f"SET LOCAL transaction_timeout = {int(timeout)}")
                await connection.execute(f"SET LOCAL statement_timeout = {int(timeout)}")
                await connection.execute(
                    f"SET LOCAL idle_in_transaction_session_timeout = {int(timeout)}"
                )
            yield connection

    async def insert(self, connection: PgConnection, document: Mapping[str, Any]) -> bool:
        customer = _text(document.get("customer_id"), "customer_id")
        entry_id = _text(document.get("id"), "entry id")
        body = {k: v for k, v in document.items() if not k.startswith("_") and k != TS_FIELD}
        return await connection.fetchval(_INSERT, customer, entry_id, body, new_etag()) is not None

    async def append(self, document: Mapping[str, Any]) -> bool:
        """Create if absent; ``True`` when this call created it."""
        async with self.writer() as connection:
            return await self.insert(connection, document)

    async def read_after(
        self, customer_id: str, after: tuple[int, str] | None, limit: int
    ) -> list[OutboxRow]:
        customer = _text(customer_id, "customer_id")
        if limit < 1:
            return []
        ts, entry_id = (-1, "") if after is None else after
        async with self._db.connection() as connection:
            rows = await connection.fetch(_READ, customer, ts, entry_id, self._settle, limit)
        return [
            OutboxRow(row["ts"], {k: v for k, v in row["doc"].items() if k != TS_FIELD})
            for row in rows
        ]
