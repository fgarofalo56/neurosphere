"""Apply the migrations to a database, and verify that a database carries exactly them.

Applying is an explicit operator step (``python -m neurosphere_adapters_postgres.schema --apply``);
nothing in this package applies migrations at import, startup or request time. Startup calls
:func:`verify_schema`, which only reads.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Sequence
from typing import TYPE_CHECKING, Any, Final

from neurosphere_adapters_postgres.errors import SchemaDriftError
from neurosphere_adapters_postgres.schema.migrations import Migration, load_migrations
from neurosphere_adapters_postgres.schema.tables import (
    APPEND_ONLY_BODY,
    AUDIT_TRIGGERS,
    PgTable,
    append_only_function,
    declared_tables,
)

if TYPE_CHECKING:
    from neurosphere_adapters_postgres.pool import PgConnection, PgDatabase

__all__ = ["LEDGER_TABLE", "apply_migrations", "verify_schema"]

LEDGER_TABLE: Final = "ns_schema_migrations"
#: A migration may build an index on a large table; the request-time limits do not fit.
_MIGRATION_TIMEOUT_SECONDS: Final = 3600.0
_LOCK_TIMEOUT_SECONDS: Final = 60

_CREATE_LEDGER: Final = """CREATE TABLE "ns_schema_migrations" (
    "version" integer PRIMARY KEY,
    "name" text NOT NULL,
    "checksum" text NOT NULL,
    "applied_at" timestamptz NOT NULL DEFAULT now()
)"""
_READ_LEDGER: Final = (
    'SELECT "version", "name", "checksum" FROM "ns_schema_migrations" ORDER BY "version"'
)
_RECORD: Final = (
    'INSERT INTO "ns_schema_migrations" ("version", "name", "checksum") VALUES ($1, $2, $3)'
)
_LEDGER_EXISTS: Final = """
SELECT EXISTS (
    SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
    WHERE n.nspname = $1 AND c.relname = $2
)
"""
_COLUMNS: Final = """
SELECT c.relname::text AS "table", a.attname::text AS "column",
       format_type(a.atttypid, a.atttypmod) AS "type", a.attnotnull AS "required"
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped
WHERE n.nspname = $1 AND c.relkind IN ('r', 'p')
"""
_UNIQUE_KEYS: Final = """
SELECT c.relname::text AS "table", i.indisprimary AS "primary",
       array_agg(a.attname::text ORDER BY k.position) AS "columns"
FROM pg_index i
JOIN pg_class c ON c.oid = i.indrelid
JOIN pg_namespace n ON n.oid = c.relnamespace
CROSS JOIN LATERAL unnest(i.indkey::int2[]) WITH ORDINALITY AS k(attnum, position)
JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum = k.attnum
WHERE n.nspname = $1 AND i.indisunique AND i.indisvalid AND i.indpred IS NULL
GROUP BY c.relname, i.indexrelid, i.indisprimary
"""
#: Enabled ALWAYS, unconditional (no WHEN, no UPDATE OF column list), and calling a plpgsql
#: function of the same schema.
_ALWAYS_TRIGGERS: Final = """
SELECT c.relname::text AS "table", t.tgname::text AS "trigger",
       t.tgtype::int AS "type", p.proname::text AS "function", p.prosrc AS "body"
FROM pg_trigger t
JOIN pg_class c ON c.oid = t.tgrelid
JOIN pg_namespace n ON n.oid = c.relnamespace
JOIN pg_proc p ON p.oid = t.tgfoid AND p.pronamespace = n.oid
JOIN pg_language l ON l.oid = p.prolang AND l.lanname = 'plpgsql'
WHERE n.nspname = $1 AND NOT t.tgisinternal AND t.tgenabled = 'A'
  AND t.tgqual IS NULL AND cardinality(t.tgattr::int2[]) = 0
"""


def _lock_key(schema: str) -> int:
    digest = hashlib.sha256(f"neurosphere-schema-migrations:{schema}".encode()).digest()
    return int.from_bytes(digest[:8], "big", signed=True)


def _pending(rows: Sequence[Any], migrations: Sequence[Migration]) -> tuple[Migration, ...]:
    """Migrations not applied yet. Refuses unless the applied ones are an exact prefix."""
    shipped = {m.version: m for m in migrations}
    for row in rows:
        migration = shipped.get(row["version"])
        if migration is None or migration.name != row["name"]:
            raise SchemaDriftError(
                f"the database applied migration {row['version']}, which this build does not know"
            )
        if migration.checksum != row["checksum"]:
            raise SchemaDriftError(
                f"migration {row['version']} changed after the database applied it"
            )
    if [row["version"] for row in rows] != list(range(1, len(rows) + 1)):
        raise SchemaDriftError("the database is missing an earlier migration")
    return tuple(migrations[len(rows) :])


async def apply_migrations(
    db: PgDatabase, *, migrations: Sequence[Migration] | None = None
) -> tuple[int, ...]:
    """Apply what is missing and return the versions applied (empty: nothing to do).

    Everything runs in one transaction under an advisory lock, so concurrent runs queue and a
    failure leaves the database unchanged. Raises ``SchemaDriftError`` before any change when the
    applied migrations are not a prefix of the shipped ones.
    """
    shipped = load_migrations() if migrations is None else tuple(migrations)
    applied: list[int] = []
    async with db.connection() as connection, connection.transaction():
        await connection.execute("SET LOCAL statement_timeout = 0")
        await connection.execute(f"SET LOCAL lock_timeout = '{_LOCK_TIMEOUT_SECONDS}s'")
        await connection.execute(
            "SELECT pg_advisory_xact_lock($1)",
            _lock_key(db.schema),
            timeout=_LOCK_TIMEOUT_SECONDS + 5,
        )
        exists = await connection.fetchval(
            "SELECT EXISTS (SELECT 1 FROM pg_namespace WHERE nspname = $1)", db.schema
        )
        if not exists:
            # Not IF NOT EXISTS: that needs CREATE on the database even when the schema is there.
            # The settings validated the name as a plain identifier.
            await connection.execute(f'CREATE SCHEMA "{db.schema}"')
        if not await connection.fetchval(_LEDGER_EXISTS, db.schema, LEDGER_TABLE):
            await connection.execute(_CREATE_LEDGER)
        for migration in _pending(await connection.fetch(_READ_LEDGER), shipped):
            await connection.execute(migration.sql, timeout=_MIGRATION_TIMEOUT_SECONDS)
            await connection.execute(_RECORD, migration.version, migration.name, migration.checksum)
            applied.append(migration.version)
    return tuple(applied)


def _expected_columns(table: PgTable) -> dict[str, tuple[str, bool]]:
    columns: dict[str, tuple[str, bool]] = {c: ("text", True) for c in table.key_columns}
    if table.append_only:
        columns["sequence"] = ("bigint", True)
    columns["doc"] = ("json" if table.append_only else "jsonb", True)
    columns["etag"] = ("text", True)
    columns["expires_at"] = ("timestamp with time zone", False)
    return columns


def _expected_triggers(table: PgTable) -> set[tuple[str, str, int, str, str]]:
    function = append_only_function(table)
    return {
        (table.name, name, kind, function, APPEND_ONLY_BODY)
        for name, (_, kind) in AUDIT_TRIGGERS.items()
    }


async def _check_structure(
    connection: PgConnection, schema: str, tables: Iterable[PgTable]
) -> None:
    """The guarantees the stores rely on: columns, keys and the append-only triggers."""
    columns: dict[str, dict[str, tuple[str, bool]]] = {}
    for row in await connection.fetch(_COLUMNS, schema):
        columns.setdefault(row["table"], {})[row["column"]] = (row["type"], row["required"])
    primary: dict[str, tuple[str, ...]] = {}
    unique: set[tuple[str, tuple[str, ...]]] = set()
    for row in await connection.fetch(_UNIQUE_KEYS, schema):
        key = tuple(row["columns"])
        unique.add((row["table"], key))
        if row["primary"]:
            primary[row["table"]] = key
    triggers = {
        (row["table"], row["trigger"], row["type"], row["function"], row["body"])
        for row in await connection.fetch(_ALWAYS_TRIGGERS, schema)
    }
    for table in tables:
        if columns.get(table.name) != _expected_columns(table):
            raise SchemaDriftError(f"table {table.name} is missing or has other columns")
        if primary.get(table.name) != table.key_columns:
            raise SchemaDriftError(f"table {table.name} has another primary key")
        if table.append_only and (
            (table.name, (*table.partition_columns, "sequence")) not in unique
            or not _expected_triggers(table) <= triggers
        ):
            raise SchemaDriftError(f"table {table.name} lost an append-only guard")


async def verify_schema(
    db: PgDatabase,
    *,
    migrations: Sequence[Migration] | None = None,
    tables: Iterable[PgTable] | None = None,
) -> None:
    """Raise ``SchemaDriftError`` unless the database carries exactly the shipped schema.

    Read-only. Covers an unapplied, unknown, changed or missing migration, and tables whose
    columns, keys or append-only triggers were altered by hand.
    """
    shipped = load_migrations() if migrations is None else tuple(migrations)
    async with db.connection() as connection:
        if not await connection.fetchval(_LEDGER_EXISTS, db.schema, LEDGER_TABLE):
            raise SchemaDriftError("the schema migrations were never applied to this database")
        pending = _pending(await connection.fetch(_READ_LEDGER), shipped)
        if pending:
            raise SchemaDriftError(f"{len(pending)} schema migration(s) are not applied")
        await _check_structure(
            connection, db.schema, declared_tables() if tables is None else tables
        )
