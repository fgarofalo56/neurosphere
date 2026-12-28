"""``PgCollection``: documents of one container table, always inside one partition.

Isolation. Every call takes ``partition``: a mapping from each partition column of the table to a
non-empty string. A missing, extra or empty value is refused before a connection is used. Every
statement binds the partition values, the stored partition columns come from the call, and a
document that does not carry the same values is refused. Four reads span partitions.
:meth:`PgCollection.query_partitions` takes a listed set, each partition fully bound. The other
three need ``allow_cross_partition`` on the collection:
:meth:`PgCollection.query_customer` (one customer's partitions),
:meth:`PgCollection.query_across_partitions` (one customer and cloud) and
:meth:`PgCollection.query_everything` (for reads a store Protocol declares as global).

Documents. A returned document is a new ``dict`` with the concurrency token under ``_etag``, so
code written for Cosmos rows keeps working. On write every top-level key that starts with ``_`` is
dropped, which makes "read, change, write back" safe. ``ttl`` inside a document is ordinary data:
expiry is set only by the ``ttl_seconds`` argument, and each write replaces the previous expiry.

Expiry. An expired row is absent for every operation here, whether or not the sweeper has run.
Creating a document over an expired row succeeds.

Errors. ``AlreadyExistsError``: create over a live document. ``StaleVersionError``: the document
exists with another etag. ``NotFoundError``: no live document. ``AlreadyExistsError`` is a subclass
of ``StaleVersionError``, so catch it first. Driver failures arrive translated (see ``errors``).

Statements are fixed templates. Values are always bound; field names must be in the allowlist given
at construction and be plain identifiers. Comparison is typed JSON equality, as in Cosmos: the
string ``"5"`` is not the number ``5``. Ordering and keyset paging compare text in code point order
(``COLLATE "C"``), like Cosmos and the in-memory twins.
"""

from __future__ import annotations

import uuid
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator, Iterable, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final, Literal, get_args

from neurosphere_core.errors import (
    InternalError,
    InvalidSchemaError,
    NotFoundError,
    StaleVersionError,
)
from neurosphere_core.platform.errors import AlreadyExistsError
from neurosphere_core.stores.containers import container_spec

from neurosphere_adapters_postgres.errors import translating_pg
from neurosphere_adapters_postgres.schema.tables import IDENTIFIER, PgTable, table_for

if TYPE_CHECKING:
    from neurosphere_adapters_postgres.pool import PgConnection, PgDatabase

__all__ = [
    "ETAG_FIELD",
    "MAX_PARTITIONS",
    "MAX_QUERY_LIMIT",
    "Comparison",
    "Document",
    "Partition",
    "PgCollection",
    "PgQuery",
    "PgTransaction",
    "Scalar",
    "Statement",
    "StatementBuilder",
    "new_etag",
]

Document = dict[str, Any]
Partition = Mapping[str, str]
Scalar = str | int | bool | None
Comparison = Literal["<", "<=", ">", ">="]
_COMPARISONS: Final = frozenset(get_args(Comparison))

ETAG_FIELD: Final = "_etag"
#: The ceiling of ``catalog.repo.backend.Query``.
MAX_QUERY_LIMIT: Final = 100_000
MAX_PARTITIONS: Final = 1_000

REASON_PARTITION: Final = "postgres_partition_required"
REASON_DOCUMENT: Final = "postgres_document_invalid"

_LIVE: Final = '(t."expires_at" IS NULL OR t."expires_at" > statement_timestamp())'


@dataclass(frozen=True, slots=True, kw_only=True)
class PgQuery:
    """One bounded read. Predicates are joined with AND; ``either`` is one OR group.

    ``order`` sorts by one text field; documents without it are left out. ``after`` continues
    strictly past that value, so paging is loss-free only when the field is unique in the result.
    """

    limit: int
    eq: tuple[tuple[str, Scalar], ...] = ()
    any_of: tuple[tuple[str, tuple[str | int | bool, ...]], ...] = ()
    """Membership. An empty tuple of values matches nothing."""
    either: tuple[tuple[str, Scalar], ...] = ()
    order: str | None = None
    descending: bool = False
    after: str | None = None
    compare: tuple[tuple[str, Comparison, str], ...] = ()
    """Range predicates on string fields, in code point order (as Cosmos compares strings). A
    document whose field is absent or not a string never matches."""
    present: tuple[str, ...] = ()
    """Fields the document must carry (``IS_DEFINED``)."""
    contains: tuple[tuple[str, Any], ...] = ()
    """JSON containment: the field (an array or object) contains the given value."""
    after_key: tuple[str, str] | None = None
    """Keyset on ``(order field, id)``: continues strictly past that pair, so paging is loss-free
    when the order field repeats."""

    def __post_init__(self) -> None:
        if not 1 <= self.limit <= MAX_QUERY_LIMIT:
            raise ValueError(f"limit must be in 1..{MAX_QUERY_LIMIT}")
        if (self.after is not None or self.after_key is not None) and self.order is None:
            raise ValueError("after requires order")
        if any(op not in _COMPARISONS for _, op, _ in self.compare):
            raise ValueError("unknown comparison")


@dataclass(frozen=True, slots=True)
class Statement:
    """SQL text built from fixed fragments, and the values bound to it."""

    sql: str
    args: tuple[Any, ...]


class _Args:
    """Collects bound values and hands out their placeholders."""

    def __init__(self) -> None:
        self.values: list[Any] = []

    def add(self, value: Any) -> str:
        self.values.append(value)
        return f"${len(self.values)}"


def _is_storable_text(value: object) -> bool:
    """A non-empty string that PostgreSQL text can hold (no NUL, no lone surrogate)."""
    if not isinstance(value, str) or not value or "\0" in value:
        return False
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _checked_text(value: Any, what: str, reason: str) -> str:
    if not _is_storable_text(value):
        raise InvalidSchemaError(f"{what} must be a non-empty string", reason=reason)
    return value


def new_etag() -> str:
    """A new concurrency token, in double quotes as Cosmos and the in-memory twins return it.

    The API routes quote a bare etag for the ``ETag`` header and compare ``If-Match`` as it comes,
    so a token stored without quotes would never match again.
    """
    return f'"{uuid.uuid4().hex}"'


def _etag(value: Any) -> str:
    """What to compare with the stored etag. A value that is no etag matches nothing, so the
    database still decides between stale and missing.
    """
    return value if _is_storable_text(value) else ""


class StatementBuilder:
    """Every statement ``PgCollection`` can run. Pure: no connection, no I/O.

    Each public method except ``partition_values`` is one template. All of them bind the partition
    values first (``$1`` onwards), except ``query_across_partitions``, which binds customer and
    cloud.
    """

    def __init__(self, table: PgTable, fields: Iterable[str] = ()) -> None:
        names = frozenset(fields)
        for name in (table.name, *table.key_columns, *names):
            if not isinstance(name, str) or IDENTIFIER.fullmatch(name) is None:
                raise ValueError("table, column and field names must be plain identifiers")
        self.table = table
        self.fields = names
        self._from = f'"{table.name}" AS t'

    # ------------------------------------------------------------------ input checks

    def partition_values(self, partition: Partition) -> tuple[str, ...]:
        """The partition values in column order; refused unless exactly the table's columns."""
        columns = self.table.partition_columns
        if not isinstance(partition, Mapping) or set(partition) != set(columns):
            raise InvalidSchemaError(
                f"a partition needs exactly these values: {', '.join(columns)}",
                reason=REASON_PARTITION,
            )
        return tuple(
            _checked_text(partition[c], f"partition value {c}", REASON_PARTITION) for c in columns
        )

    def _key_values(self, partition: Partition, document_id: str) -> tuple[str, ...]:
        values = self.partition_values(partition)
        checked = _checked_text(document_id, "document id", REASON_DOCUMENT)
        if "id" not in self.table.partition_columns:
            return (*values, checked)
        if partition["id"] != checked:
            raise InvalidSchemaError("the id is not in this partition", reason=REASON_PARTITION)
        return values

    def _stored(self, partition: Partition, document: Mapping[str, Any]) -> tuple[str, Document]:
        """The id and the body to store, once the document agrees with ``partition``."""
        self.partition_values(partition)
        body = {k: v for k, v in document.items() if not k.startswith("_")}
        for column in self.table.partition_columns:
            if body.get(column) != partition[column]:
                raise InvalidSchemaError(
                    f"the document's {column} is not the partition it is written to",
                    reason=REASON_PARTITION,
                )
        return _checked_text(body.get("id"), "document id", REASON_DOCUMENT), body

    def _ttl(self, ttl_seconds: int | None) -> float | None:
        if ttl_seconds is None:
            default = self.table.default_ttl
            return None if default is None else float(default)
        if not self.table.ttl:
            raise ValueError(f"container {self.table.container!r} has no TTL")
        if isinstance(ttl_seconds, bool) or ttl_seconds < 1:
            raise ValueError("ttl_seconds must be at least 1")
        return float(ttl_seconds)

    # ------------------------------------------------------------------ fragments

    def _field(self, name: str) -> str:
        if name not in self.fields:  # the allowlist holds plain identifiers only
            raise ValueError("field is not allowlisted for this collection")
        return f"t.\"doc\" -> '{name}'"

    def _where_key(self, args: _Args, partition: Partition, document_id: str) -> str:
        values = self._key_values(partition, document_id)
        return " AND ".join(
            f't."{column}" = {args.add(value)}'
            for column, value in zip(self.table.key_columns, values, strict=True)
        )

    def _expiry(self, args: _Args, ttl_seconds: int | None) -> str:
        """NULL seconds give a NULL expiry: the document never expires."""
        return f"statement_timestamp() + make_interval(secs => {args.add(self._ttl(ttl_seconds))})"

    def _equals(self, args: _Args, name: str, value: Scalar) -> str:
        if value is None:  # the driver sends None as SQL NULL, which equals nothing
            return f"({self._field(name)}) = 'null'::jsonb"
        return f"({self._field(name)}) = {args.add(value)}::jsonb"

    def _text(self, name: str) -> str:
        """The field as text in code point order."""
        self._field(name)
        if name == "id":  # the column holds the document's own id, and is indexed
            return 't."id" COLLATE "C"'
        return f'(t."doc" ->> \'{name}\') COLLATE "C"'

    def _predicates(self, args: _Args, scope: str, query: PgQuery) -> list[str]:
        clauses = [scope, _LIVE]
        clauses += [self._equals(args, name, value) for name, value in query.eq]
        clauses += [
            f"({self._field(name)}) = ANY({args.add(list(values))}::jsonb[])"
            for name, values in query.any_of
        ]
        if query.either:
            group = [self._equals(args, name, value) for name, value in query.either]
            clauses.append(f"({' OR '.join(group)})")
        for name, op, value in query.compare:
            clauses.append(f"jsonb_typeof({self._field(name)}) = 'string'")
            clauses.append(f"{self._text(name)} {op} {args.add(value)}::text")
        clauses += [f"({self._field(name)}) IS NOT NULL" for name in query.present]
        clauses += [
            f"({self._field(name)}) @> {args.add(value)}::jsonb" for name, value in query.contains
        ]
        return clauses

    def _select(self, args: _Args, scope: str, query: PgQuery) -> Statement:
        clauses = self._predicates(args, scope, query)
        ordering = ""
        if query.order is not None:
            key = self._text(query.order)
            clauses.append(f"{key} IS NOT NULL")
            if query.after_key is not None:
                value, last_id = (args.add(part) for part in query.after_key)
                past = "<" if query.descending else ">"
                pair = f'({key}, t."id" COLLATE "C")'
                clauses.append(f"{pair} {past} ({value}::text, {last_id}::text)")
            if query.after is not None:
                after = args.add(query.after)
                clauses.append(f"{key} {'<' if query.descending else '>'} {after}::text")
            direction = "DESC" if query.descending else "ASC"
            ordering = f' ORDER BY {key} {direction}, t."id" COLLATE "C" {direction}'
        sql = (
            f'SELECT t."doc", t."etag" FROM {self._from}'  # noqa: S608 - fixed fragments
            f" WHERE {' AND '.join(clauses)}{ordering} LIMIT {args.add(query.limit)}::bigint"
        )
        return Statement(sql, tuple(args.values))

    def _write(
        self, partition: Partition, document: Mapping[str, Any], ttl_seconds: int | None, guard: str
    ) -> Statement:
        document_id, body = self._stored(partition, document)
        args = _Args()
        columns = self.table.key_columns
        values = [args.add(value) for value in self._key_values(partition, document_id)]
        values += [f"{args.add(body)}::jsonb", f"{args.add(new_etag())}::text"]
        values.append(self._expiry(args, ttl_seconds))
        names = ", ".join(f'"{c}"' for c in (*columns, "doc", "etag", "expires_at"))
        keys = ", ".join(f'"{c}"' for c in columns)
        sql = (
            f"INSERT INTO {self._from} ({names}) VALUES ({', '.join(values)})"  # noqa: S608
            f' ON CONFLICT ({keys}) DO UPDATE SET "doc" = EXCLUDED."doc",'
            f' "etag" = EXCLUDED."etag", "expires_at" = EXCLUDED."expires_at"{guard}'
            ' RETURNING t."doc", t."etag"'
        )
        return Statement(sql, tuple(args.values))

    def _locked(self, where: str) -> str:
        """Lock the live row and read its current etag. The outcome is decided from this one read,
        in the same statement as the write, so a concurrent writer cannot change the answer.
        """
        return (
            f'WITH locked AS (SELECT t."etag" FROM {self._from}'  # noqa: S608
            f" WHERE {where} AND {_LIVE} FOR UPDATE)"
        )

    # ------------------------------------------------------------------ templates

    def get(self, partition: Partition, document_id: str) -> Statement:
        args = _Args()
        where = self._where_key(args, partition, document_id)
        sql = f'SELECT t."doc", t."etag" FROM {self._from} WHERE {where} AND {_LIVE}'  # noqa: S608
        return Statement(sql, tuple(args.values))

    def get_for_update(self, partition: Partition, document_id: str) -> Statement:
        read = self.get(partition, document_id)
        return Statement(f"{read.sql} FOR UPDATE", read.args)

    def insert(
        self, partition: Partition, document: Mapping[str, Any], *, ttl_seconds: int | None = None
    ) -> Statement:
        """No row returned: a live document exists. An expired row is taken over."""
        guard = ' WHERE t."expires_at" <= statement_timestamp()'
        return self._write(partition, document, ttl_seconds, guard)

    def upsert(
        self, partition: Partition, document: Mapping[str, Any], *, ttl_seconds: int | None = None
    ) -> Statement:
        return self._write(partition, document, ttl_seconds, "")

    def replace(
        self,
        partition: Partition,
        document: Mapping[str, Any],
        *,
        if_match: str,
        ttl_seconds: int | None = None,
    ) -> Statement:
        """One row: ``found`` (a live document exists) and the new document, NULL when stale."""
        document_id, body = self._stored(partition, document)
        args = _Args()
        where = self._where_key(args, partition, document_id)
        match = args.add(_etag(if_match))
        assignments = (
            f'"doc" = {args.add(body)}::jsonb, "etag" = {args.add(new_etag())}::text,'
            f' "expires_at" = {self._expiry(args, ttl_seconds)}'
        )
        sql = (
            f"{self._locked(where)}, changed AS ("  # noqa: S608
            f"UPDATE {self._from} SET {assignments} FROM locked"
            f' WHERE {where} AND t."etag" = {match} AND locked."etag" = {match}'
            ' RETURNING t."doc", t."etag")'
            ' SELECT s."found", changed."doc", changed."etag"'
            ' FROM (SELECT count(*) > 0 AS "found" FROM locked) AS s LEFT JOIN changed ON true'
        )
        return Statement(sql, tuple(args.values))

    def delete(
        self, partition: Partition, document_id: str, *, if_match: str | None = None
    ) -> Statement:
        """One row: ``found`` and ``etag`` of the deleted document (NULL when stale).

        Never join on ``locked."etag"``: after a lock wait ``locked`` holds the new etag while
        ``t`` is still scanned from the older snapshot, so an unconditional delete matched nothing.
        """
        args = _Args()
        where = self._where_key(args, partition, document_id)
        match = "" if if_match is None else f' AND t."etag" = {args.add(_etag(if_match))}'
        sql = (
            f"{self._locked(where)}, changed AS ("  # noqa: S608
            f"DELETE FROM {self._from} USING locked"
            f' WHERE {where}{match} RETURNING t."etag")'
            ' SELECT s."found", changed."etag"'
            ' FROM (SELECT count(*) > 0 AS "found" FROM locked) AS s LEFT JOIN changed ON true'
        )
        return Statement(sql, tuple(args.values))

    def _scope(self, args: _Args, partition: Partition) -> str:
        return " AND ".join(
            f't."{column}" = {args.add(value)}'
            for column, value in zip(
                self.table.partition_columns, self.partition_values(partition), strict=True
            )
        )

    def query(self, partition: Partition, query: PgQuery) -> Statement:
        args = _Args()
        return self._select(args, self._scope(args, partition), query)

    def count(self, partition: Partition, query: PgQuery) -> Statement:
        """One row, ``total``: the matching documents of one partition. ``limit`` and ordering
        are ignored."""
        args = _Args()
        clauses = self._predicates(args, self._scope(args, partition), query)
        sql = (
            f'SELECT count(*) AS "total" FROM {self._from}'  # noqa: S608 - fixed fragments
            f" WHERE {' AND '.join(clauses)}"
        )
        return Statement(sql, tuple(args.values))

    def query_customer(self, customer_id: str, query: PgQuery) -> Statement:
        """Every partition of one customer, for tables partitioned on the customer first."""
        if self.table.partition_columns[0] != "customer_id":
            raise ValueError("the table is not partitioned by customer")
        args = _Args()
        customer = args.add(_checked_text(customer_id, "customer_id", REASON_PARTITION))
        return self._select(args, f't."customer_id" = {customer}', query)

    def query_everything(self, query: PgQuery) -> Statement:
        """Every partition. Only for the reads a store Protocol declares as global."""
        return self._select(_Args(), "true", query)

    def query_partitions(self, partitions: Sequence[Partition], query: PgQuery) -> Statement:
        """``query`` over an explicit, non-empty list of partitions, each fully bound."""
        if not 1 <= len(partitions) <= MAX_PARTITIONS:
            raise InvalidSchemaError(
                f"name between 1 and {MAX_PARTITIONS} partitions", reason=REASON_PARTITION
            )
        rows = [self.partition_values(partition) for partition in partitions]
        args = _Args()
        arrays = ", ".join(f"{args.add(list(v))}::text[]" for v in zip(*rows, strict=True))
        columns = ", ".join(f't."{c}"' for c in self.table.partition_columns)
        scope = f"({columns}) IN (SELECT * FROM unnest({arrays}))"  # noqa: S608
        return self._select(args, scope, query)

    def query_across_partitions(self, *, cloud: str, customer_id: str, query: PgQuery) -> Statement:
        """The only template without partition values: bound to one customer and cloud instead."""
        args = _Args()
        customer = args.add(_checked_text(customer_id, "customer_id", REASON_PARTITION))
        named_cloud = args.add(_checked_text(cloud, "cloud", REASON_PARTITION))
        scope = (
            f"(t.\"doc\" -> 'customer_id') = {customer}::jsonb"
            f" AND (t.\"doc\" -> 'cloud') = {named_cloud}::jsonb"
        )
        return self._select(args, scope, query)


def _document(row: Any) -> Document:
    document = dict(row["doc"])
    document[ETAG_FIELD] = row["etag"]
    return document


class _Operations(ABC):
    """Runs built statements and turns their rows into results."""

    _statements: StatementBuilder

    @abstractmethod
    async def _fetch(self, statement: Statement) -> list[Any]:
        """Run ``statement`` and return its rows."""

    async def _run_read(self, statement: Statement) -> Document | None:
        rows = await self._fetch(statement)
        return _document(rows[0]) if rows else None

    async def _run_query(self, statement: Statement) -> list[Document]:
        return [_document(row) for row in await self._fetch(statement)]

    async def _run_insert(self, statement: Statement) -> Document:
        rows = await self._fetch(statement)
        if not rows:
            raise AlreadyExistsError("a document with this id already exists")
        return _document(rows[0])

    async def _run_upsert(self, statement: Statement) -> Document:
        return _document((await self._fetch(statement))[0])

    async def _run_guarded(self, statement: Statement) -> Any:
        row = (await self._fetch(statement))[0]
        if not row["found"]:
            raise NotFoundError("the document does not exist")
        if row["etag"] is None:
            raise StaleVersionError("the document changed since it was read")
        return row


class PgTransaction(_Operations):
    """The collection's operations on one connection, pinned to one partition.

    Created by :meth:`PgCollection.transaction` and usable only inside that block.
    ``NotFoundError``, ``StaleVersionError`` and the ``AlreadyExistsError`` of ``insert`` leave the
    transaction usable; let them escape the block to roll back.
    """

    def __init__(
        self, connection: PgConnection, statements: StatementBuilder, partition: Partition
    ) -> None:
        self._connection = connection
        self._statements = statements
        self._partition = dict(partition)
        self._open = True
        self._broken = False

    async def _fetch(self, statement: Statement) -> list[Any]:
        if not self._open:
            raise RuntimeError("the transaction has ended")
        try:
            with translating_pg():
                return await self._connection.fetch(statement.sql, *statement.args)
        except BaseException:
            self._broken = True  # the server aborted it: COMMIT would silently roll back
            raise

    def _end(self) -> bool:
        """Close the object; True when a statement failed, so nothing can be committed."""
        self._open = False
        return self._broken

    async def get(self, document_id: str) -> Document | None:
        return await self._run_read(self._statements.get(self._partition, document_id))

    async def get_for_update(self, document_id: str) -> Document | None:
        """Read and lock the row until the transaction ends. An absent document locks nothing."""
        return await self._run_read(self._statements.get_for_update(self._partition, document_id))

    async def insert(
        self, document: Mapping[str, Any], *, ttl_seconds: int | None = None
    ) -> Document:
        return await self._run_insert(
            self._statements.insert(self._partition, document, ttl_seconds=ttl_seconds)
        )

    async def replace(
        self, document: Mapping[str, Any], *, if_match: str, ttl_seconds: int | None = None
    ) -> Document:
        statement = self._statements.replace(
            self._partition, document, if_match=if_match, ttl_seconds=ttl_seconds
        )
        return _document(await self._run_guarded(statement))

    async def upsert(
        self, document: Mapping[str, Any], *, ttl_seconds: int | None = None
    ) -> Document:
        return await self._run_upsert(
            self._statements.upsert(self._partition, document, ttl_seconds=ttl_seconds)
        )

    async def delete(self, document_id: str, *, if_match: str | None = None) -> None:
        await self._run_guarded(
            self._statements.delete(self._partition, document_id, if_match=if_match)
        )

    async def query(self, query: PgQuery) -> list[Document]:
        return await self._run_query(self._statements.query(self._partition, query))


class PgCollection(_Operations):
    """Documents of one container. See the module docstring for the rules.

    ``container`` is a name in ``CONTAINERS`` or a :class:`PgTable`. ``fields`` are the top-level
    document fields that queries may name. ``allow_cross_partition`` enables
    :meth:`query_across_partitions`; only the catalog engine needs it.
    """

    def __init__(
        self,
        db: PgDatabase,
        container: str | PgTable,
        *,
        fields: Iterable[str] = (),
        allow_cross_partition: bool = False,
    ) -> None:
        if isinstance(container, PgTable):
            table = container
        else:
            table = table_for(container_spec(container))
        if table.append_only:
            raise ValueError(f"{table.name!r} is append-only; PgCollection cannot serve it")
        self._db = db
        self._statements = StatementBuilder(table, fields)
        self._allow_cross_partition = allow_cross_partition

    @property
    def table(self) -> PgTable:
        return self._statements.table

    async def _fetch(self, statement: Statement) -> list[Any]:
        async with self._db.connection() as connection:
            return await connection.fetch(statement.sql, *statement.args)

    async def get(self, partition: Partition, document_id: str) -> Document | None:
        """The live document, or ``None``."""
        return await self._run_read(self._statements.get(partition, document_id))

    async def insert(
        self, partition: Partition, document: Mapping[str, Any], *, ttl_seconds: int | None = None
    ) -> Document:
        """Create; ``AlreadyExistsError`` when a live document has this id in the partition."""
        return await self._run_insert(
            self._statements.insert(partition, document, ttl_seconds=ttl_seconds)
        )

    async def replace(
        self,
        partition: Partition,
        document: Mapping[str, Any],
        *,
        if_match: str,
        ttl_seconds: int | None = None,
    ) -> Document:
        """Replace when the etag matches; ``StaleVersionError`` or ``NotFoundError`` otherwise."""
        statement = self._statements.replace(
            partition, document, if_match=if_match, ttl_seconds=ttl_seconds
        )
        return _document(await self._run_guarded(statement))

    async def upsert(
        self, partition: Partition, document: Mapping[str, Any], *, ttl_seconds: int | None = None
    ) -> Document:
        """Create or overwrite, without a concurrency check."""
        return await self._run_upsert(
            self._statements.upsert(partition, document, ttl_seconds=ttl_seconds)
        )

    async def delete(
        self, partition: Partition, document_id: str, *, if_match: str | None = None
    ) -> None:
        """Delete; ``NotFoundError`` when absent, ``StaleVersionError`` when ``if_match`` is old."""
        await self._run_guarded(self._statements.delete(partition, document_id, if_match=if_match))

    async def query(self, partition: Partition, query: PgQuery) -> list[Document]:
        return await self._run_query(self._statements.query(partition, query))

    async def query_partitions(
        self, partitions: Sequence[Partition], query: PgQuery
    ) -> list[Document]:
        """One ordered, limited result over several named partitions (for example the allowed
        domains of a scope). Refuses an empty list: an empty scope is the caller's answer to give.
        """
        return await self._run_query(self._statements.query_partitions(partitions, query))

    async def count(self, partition: Partition, query: PgQuery) -> int:
        """How many documents of one partition match; no document is read into the process."""
        return int((await self._fetch(self._statements.count(partition, query)))[0]["total"])

    async def query_customer(self, customer_id: str, query: PgQuery) -> list[Document]:
        """Every partition of one customer (requires ``allow_cross_partition``)."""
        if not self._allow_cross_partition:
            raise ValueError("this collection does not allow cross-partition queries")
        return await self._run_query(self._statements.query_customer(customer_id, query))

    async def query_everything(self, query: PgQuery) -> list[Document]:
        """Every customer (requires ``allow_cross_partition``). Never serve a caller's scope."""
        if not self._allow_cross_partition:
            raise ValueError("this collection does not allow cross-partition queries")
        return await self._run_query(self._statements.query_everything(query))

    async def query_across_partitions(
        self, *, cloud: str, customer_id: str, query: PgQuery
    ) -> list[Document]:
        """Every partition of one customer in one cloud. Never derive it from caller input."""
        if not self._allow_cross_partition:
            raise ValueError("this collection does not allow cross-partition queries")
        return await self._run_query(
            self._statements.query_across_partitions(
                cloud=cloud, customer_id=customer_id, query=query
            )
        )

    @asynccontextmanager
    async def transaction(self, partition: Partition) -> AsyncIterator[PgTransaction]:
        """One ``READ COMMITTED`` transaction: commits when the block ends, rolls back on error."""
        self._statements.partition_values(partition)
        async with self._db.connection() as connection, connection.transaction():
            transaction = PgTransaction(connection, self._statements, partition)
            try:
                yield transaction
            finally:
                broken = transaction._end()
            if broken:
                raise InternalError(
                    "a statement failed, so the transaction was not committed",
                    reason="postgres_transaction_aborted",
                )
