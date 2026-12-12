"""``PostgresAuditStore``: the audit storage port on PostgreSQL (PRP-89 item 4).

Records live in ``audit``, one row per ``(chain_id, sequence)``. The table is append-only in the
database itself: triggers refuse UPDATE, DELETE and TRUNCATE. ``PgCollection`` cannot serve it, so
this module has its own fixed statements, and each one binds ``chain_id`` as ``$1``. The tail
pointers live in ``audit_tail``, an ordinary collection with a compare-and-swap on the etag.

Serialisation. A record is written as ``json.dumps`` text with ASCII escapes into a ``json``
column, and read back as that same text (``doc::text``), not through the pool's codec. The column
keeps the text as it is: key order, numbers, non-ASCII characters and ``U+0000`` (an escape
sequence, which ``jsonb`` refuses) all come back, whatever the encoding of the database. The hash
chain therefore verifies from what was stored. Nothing is added to the document: ``id`` is a
column, and Cosmos's ``doc_type`` is not needed in a table that holds records only.

A row whose document names another chain or sequence than its key columns is not a record of that
slot, so reads leave it out. Only somebody who bypassed the triggers can make one. It then counts
as a missing record: verification reports the gap, and no document of another chain is returned.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, Final

from neurosphere_core.audit.chain import TailPointer
from neurosphere_core.audit.store import (
    TAIL_DOC_TYPE,
    TAIL_ID,
    SequenceTakenError,
    StoredTail,
    TailConflictError,
    record_document_id,
)
from neurosphere_core.errors import StaleVersionError

from neurosphere_adapters_postgres.collection import ETAG_FIELD, PgCollection

if TYPE_CHECKING:
    from neurosphere_adapters_postgres.pool import PgDatabase

__all__ = ["PostgresAuditStore"]

#: No row returned: the slot is taken. A losing writer waits for the winner to commit first.
_CREATE: Final = (
    'INSERT INTO "audit" ("chain_id", "id", "sequence", "doc", "etag")'
    " VALUES ($1::text, $2::text, $3::bigint, $4::text::json, $5::text)"
    ' ON CONFLICT DO NOTHING RETURNING "sequence"'
)
_READ: Final = (
    'SELECT "sequence", "doc"::text AS "body" FROM "audit"'
    ' WHERE "chain_id" = $1::text AND "id" = $2::text'
)
_RANGE: Final = (
    'SELECT "sequence", "doc"::text AS "body" FROM "audit"'
    ' WHERE "chain_id" = $1::text AND "sequence" >= $2::bigint AND "sequence" < $3::bigint'
    ' ORDER BY "sequence"'
)


def _record(row: Any, chain_id: str) -> dict[str, Any] | None:
    """The stored document, or ``None`` when it does not belong to the slot it is in."""
    document = json.loads(row["body"])
    if (
        not isinstance(document, dict)
        or document.get("chain_id") != chain_id
        or document.get("sequence") != row["sequence"]
    ):
        return None
    return document


class PostgresAuditStore:
    """``neurosphere_core.audit.store.AuditStore`` on one ``PgDatabase``.

    Differs from ``CosmosAuditStore`` in one error type: replacing a tail that does not exist
    raises ``NotFoundError``, where the Cosmos store lets the SDK's own not-found error out.
    ``AuditRepository`` turns both into ``audit_write_failed``.
    """

    def __init__(self, db: PgDatabase) -> None:
        self._db = db
        self._tails = PgCollection(db, "audit_tail")

    async def read_tail(self, chain_id: str) -> StoredTail | None:
        row = await self._tails.get({"chain_id": chain_id}, TAIL_ID)
        if row is None:
            return None
        tail = TailPointer(
            chain_id=row["chain_id"], sequence=row["sequence"], record_hash=row["record_hash"]
        )
        return StoredTail(tail, row[ETAG_FIELD])

    async def create_record(
        self, chain_id: str, sequence: int, document: Mapping[str, Any]
    ) -> None:
        if document.get("chain_id") != chain_id or document.get("sequence") != sequence:
            raise ValueError("document chain_id/sequence do not match the target slot")
        record_id = record_document_id(sequence)
        body = json.dumps(dict(document), ensure_ascii=True, allow_nan=False)
        async with self._db.connection() as connection:
            created = await connection.fetchval(
                _CREATE, chain_id, record_id, sequence, body, uuid.uuid4().hex
            )
        if created is None:
            raise SequenceTakenError(record_id)

    async def read_record(self, chain_id: str, sequence: int) -> dict[str, Any] | None:
        record_id = record_document_id(sequence)
        async with self._db.connection() as connection:
            row = await connection.fetchrow(_READ, chain_id, record_id)
        if row is None or row["sequence"] != sequence:
            return None
        return _record(row, chain_id)

    async def write_tail(self, tail: TailPointer, *, if_match: str | None) -> None:
        partition = {"chain_id": tail.chain_id}
        body = {**tail.model_dump(), "id": TAIL_ID, "doc_type": TAIL_DOC_TYPE}
        try:
            if if_match is None:
                await self._tails.insert(partition, body)
            else:
                await self._tails.replace(partition, body, if_match=if_match)
        except StaleVersionError as exc:  # includes AlreadyExistsError
            raise TailConflictError(tail.chain_id) from exc

    async def query_range(self, chain_id: str, start: int, stop: int) -> list[dict[str, Any]]:
        async with self._db.connection() as connection:
            rows = await connection.fetch(_RANGE, chain_id, start, stop)
        records = (_record(row, chain_id) for row in rows)
        return [record for record in records if record is not None]
