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

A row whose document or ``id`` disagrees with its chain and sequence columns is not a record of that
slot. Only somebody who bypassed the triggers can make one. Reads return a stub for it that holds
the chain and the sequence and nothing of the document. A stub is not a valid record, so the
repository reports it everywhere: verification as ``invalid_record``, reads as
``audit_record_invalid`` and an append onto the slot as ``audit_chain_broken``. Leaving the row out
instead would hide it past the tail, where no gap shows.
"""

from __future__ import annotations

import json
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

from neurosphere_adapters_postgres.collection import ETAG_FIELD, PgCollection, new_etag

if TYPE_CHECKING:
    from neurosphere_adapters_postgres.pool import PgDatabase

__all__ = ["PostgresAuditStore"]

#: No row returned: the slot is taken. A losing writer waits for the winner to commit first.
_CREATE: Final = (
    'INSERT INTO "audit" ("chain_id", "id", "sequence", "doc", "etag")'
    " VALUES ($1::text, $2::text, $3::bigint, $4::text::json, $5::text)"
    ' ON CONFLICT DO NOTHING RETURNING "sequence"'
)
#: Either key blocks the slot for a writer, so either one finds the row that does.
_READ: Final = (
    'SELECT "id", "sequence", "doc"::text AS "body" FROM "audit"'
    ' WHERE "chain_id" = $1::text AND ("id" = $2::text OR "sequence" = $3::bigint)'
)
_RANGE: Final = (
    'SELECT "id", "sequence", "doc"::text AS "body" FROM "audit"'
    ' WHERE "chain_id" = $1::text AND "sequence" >= $2::bigint AND "sequence" < $3::bigint'
    ' ORDER BY "sequence"'
)


def _stub(chain_id: str, sequence: int) -> dict[str, Any]:
    """Stands for a row that is no record of its slot. Never valid, and shows no content."""
    return {"chain_id": chain_id, "sequence": sequence}


def _record(row: Any, chain_id: str, sequence: int) -> dict[str, Any]:
    """The document of the slot ``sequence``, or a stub when the row does not belong there."""
    document = json.loads(row["body"])
    if (
        not isinstance(document, dict)
        or document.get("chain_id") != chain_id
        or document.get("sequence") != sequence
        or row["sequence"] != sequence
        or row["id"] != record_document_id(sequence)
    ):
        return _stub(chain_id, sequence)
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
                _CREATE, chain_id, record_id, sequence, body, new_etag()
            )
        if created is None:
            raise SequenceTakenError(record_id)

    async def read_record(self, chain_id: str, sequence: int) -> dict[str, Any] | None:
        record_id = record_document_id(sequence)
        async with self._db.connection() as connection:
            rows = await connection.fetch(_READ, chain_id, record_id, sequence)
        if not rows:
            return None
        if len(rows) > 1:  # one row has the id and another one the sequence
            return _stub(chain_id, sequence)
        return _record(rows[0], chain_id, sequence)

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
        return [_record(row, chain_id, row["sequence"]) for row in rows]
