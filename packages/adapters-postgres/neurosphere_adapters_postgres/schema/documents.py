"""``DocumentStore`` and ``LedgerStore`` of the document-migration runner, on PostgreSQL.

Operator-only. ``PostgresDocumentStore.iter_documents`` reads a whole container across every
customer, which is why it lives here and not on ``PgCollection``. Request code must never use it.
The ``audit`` container is refused: its records are append-only and the hash chain covers them.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import TYPE_CHECKING, Any, Final
from uuid import uuid4

from neurosphere_core.errors import InvalidSchemaError, NotFoundError, StaleVersionError
from neurosphere_core.migrations.models import MigrationLedger
from neurosphere_core.migrations.protocols import StoredDocument
from neurosphere_core.stores.containers import container_spec

from neurosphere_adapters_postgres.collection import ETAG_FIELD, PgCollection
from neurosphere_adapters_postgres.schema.tables import DOCUMENT_LEDGER, PgTable, table_for

if TYPE_CHECKING:
    from neurosphere_adapters_postgres.pool import PgDatabase

__all__ = ["PostgresDocumentStore", "PostgresLedgerStore"]

_PAGE_SIZE: Final = 500
_LIVE: Final = '("expires_at" IS NULL OR "expires_at" > statement_timestamp())'


class PostgresDocumentStore:
    """Every live document of one container (``migrations.protocols.DocumentStore``)."""

    def __init__(
        self, db: PgDatabase, container: str | PgTable, *, page_size: int = _PAGE_SIZE
    ) -> None:
        if isinstance(container, PgTable):
            table = container
        else:
            table = table_for(container_spec(container))
        if table.append_only:
            raise InvalidSchemaError(
                "documents of an append-only container cannot be migrated",
                reason="append_only_container",
            )
        self._db = db
        self._keys = table.key_columns
        self._page_size = page_size
        n = len(self._keys)
        columns = ", ".join(f'"{c}"' for c in self._keys)
        bound = ", ".join(f"${i}::text" for i in range(1, n + 1))
        head = f'SELECT {columns}, "doc", "etag" FROM "{table.name}" WHERE {_LIVE}'  # noqa: S608
        self._first_page = f"{head} ORDER BY {columns} LIMIT $1::bigint"
        self._next_page = (
            f"{head} AND ({columns}) > ({bound}) ORDER BY {columns} LIMIT ${n + 1}::bigint"
        )
        where = " AND ".join(f'"{c}" = ${i}' for i, c in enumerate(self._keys, start=1))
        # The expiry is kept: a migration changes the shape of a document, not its lifetime.
        self._replace = (
            f'UPDATE "{table.name}" SET "doc" = ${n + 1}::jsonb, "etag" = ${n + 2}::text'  # noqa: S608
            f' WHERE {where} AND "etag" = ${n + 3} AND {_LIVE} RETURNING "doc", "etag"'
        )

    async def iter_documents(self) -> AsyncIterator[StoredDocument]:
        """Pages by primary key, so replacing documents meanwhile neither skips nor repeats one."""
        after: tuple[str, ...] = ()
        while True:
            sql = self._next_page if after else self._first_page
            async with self._db.connection() as connection:
                rows = await connection.fetch(sql, *after, self._page_size)
            for row in rows:
                yield StoredDocument(dict(row["doc"]), row["etag"])
            if len(rows) < self._page_size:
                return
            after = tuple(rows[-1][c] for c in self._keys)

    async def replace_document(self, document: dict[str, Any], *, etag: str) -> StoredDocument:
        body = {k: v for k, v in document.items() if not k.startswith("_")}
        keys = [body.get(c) for c in self._keys]
        if not all(isinstance(key, str) and key for key in keys):
            raise InvalidSchemaError("the document lost its id or a partition value")
        async with self._db.connection() as connection:
            row = await connection.fetchrow(self._replace, *keys, body, uuid4().hex, etag)
        if row is None:
            raise StaleVersionError("document changed since it was read")
        return StoredDocument(dict(row["doc"]), row["etag"])


class PostgresLedgerStore:
    """Ledger documents (``migrations.protocols.LedgerStore``) in ``ns_document_migrations``."""

    def __init__(self, db: PgDatabase) -> None:
        self._rows = PgCollection(db, table_for(DOCUMENT_LEDGER))

    async def read(self, ledger_id: str) -> MigrationLedger | None:
        row = await self._rows.get({"id": ledger_id}, ledger_id)
        if row is None:
            return None
        etag = row.pop(ETAG_FIELD)
        return MigrationLedger.model_validate({**row, "etag": etag})

    async def write(self, ledger: MigrationLedger, *, expected_etag: str | None) -> MigrationLedger:
        body = ledger.model_dump(mode="json", exclude={"etag"})
        partition = {"id": ledger.id}
        try:
            if expected_etag is None:
                row = await self._rows.insert(partition, body)
            else:
                row = await self._rows.replace(partition, body, if_match=expected_etag)
        except (StaleVersionError, NotFoundError) as exc:
            raise StaleVersionError("ledger changed since it was read") from exc
        return ledger.model_copy(update={"etag": row[ETAG_FIELD]})
