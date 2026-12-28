"""Versioned PostgreSQL DDL for the analytics table (PRP-95 item 6).

Additive and idempotent. The version ledger implements the ``AnalyticsSchemaStore`` Protocol, so
the generic migration tooling can read it. The schema name is pattern-checked; nothing else is
interpolated. This is the analytics table only, not PRP-89's product schema.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Final

from neurosphere_core.analytics.base.records import ANALYTICS_TABLE
from neurosphere_core.errors import StaleVersionError

__all__ = [
    "MIGRATIONS",
    "SCHEMA_PATTERN",
    "PostgresAnalyticsSchemaStore",
    "apply_migrations",
]

SCHEMA_PATTERN: Final = r"^[a-z_][a-z0-9_]{0,62}$"
LEDGER_TABLE: Final = "ns_schema_version"
_NAME: Final = "analytics"


def _schema(name: str) -> str:
    if not re.fullmatch(SCHEMA_PATTERN, name):
        raise ValueError("schema must be a plain lower-case identifier")
    return f'"{name}"'


@dataclass(frozen=True)
class Migration:
    version: int
    statements: tuple[str, ...]  # ``{schema}`` is the quoted schema


MIGRATIONS: Final[tuple[Migration, ...]] = (
    Migration(
        1,
        (
            f'CREATE TABLE IF NOT EXISTS {{schema}}."{ANALYTICS_TABLE}" ('
            "event_id text PRIMARY KEY, event_time timestamptz NOT NULL, cloud text NOT NULL, "
            "customer_id text NOT NULL, domain_id text, provider text, model text, "
            "span_kind text, outcome text, currency text, duration_ms bigint, "
            "input_tokens bigint, output_tokens bigint, cost_amount numeric(38,12))",
            f'CREATE INDEX IF NOT EXISTS "{ANALYTICS_TABLE}_scope" '
            f'ON {{schema}}."{ANALYTICS_TABLE}" (customer_id, cloud, event_time)',
        ),
    ),
)


class PostgresAnalyticsSchemaStore:
    """``AnalyticsSchemaStore`` over one connection (``execute`` and ``fetch``)."""

    def __init__(self, connection: Any, *, schema_name: str) -> None:
        self._connection = connection
        self._schema = _schema(schema_name)

    async def prepare(self) -> None:
        await self._connection.execute(f"CREATE SCHEMA IF NOT EXISTS {self._schema}")
        await self._connection.execute(
            f'CREATE TABLE IF NOT EXISTS {self._schema}."{LEDGER_TABLE}" '
            "(name text PRIMARY KEY, version integer NOT NULL)"
        )

    async def get_schema_version(self, name: str) -> int:
        rows = await self._connection.fetch(
            f'SELECT version FROM {self._schema}."{LEDGER_TABLE}" WHERE name = $1',  # noqa: S608
            name,
        )
        return int(rows[0][0]) if rows else 0

    async def get_schema(self, name: str) -> dict[str, Any]:
        return {"schema_version": await self.get_schema_version(name)}

    async def set_schema(self, name: str, schema: dict[str, Any], *, expected_version: int) -> None:
        version = int(schema["schema_version"])
        rows = await self._connection.fetch(
            f'INSERT INTO {self._schema}."{LEDGER_TABLE}" AS l (name, version) '
            "SELECT $1, $2 WHERE $3 = 0 "
            "ON CONFLICT (name) DO UPDATE SET version = $2 WHERE l.version = $3 "
            "RETURNING version",
            name,
            version,
            expected_version,
        )
        if not rows and expected_version != 0:
            rows = await self._connection.fetch(
                f'UPDATE {self._schema}."{LEDGER_TABLE}" SET version = $2 '  # noqa: S608
                "WHERE name = $1 AND version = $3 RETURNING version",
                name,
                version,
                expected_version,
            )
        if not rows:
            raise StaleVersionError("the schema version changed since it was read")


async def apply_migrations(connection: Any, *, schema_name: str) -> tuple[int, ...]:
    """Apply pending migrations in one transaction; return the versions applied this call."""
    store = PostgresAnalyticsSchemaStore(connection, schema_name=schema_name)
    applied: list[int] = []
    async with connection.transaction():
        await store.prepare()
        current = await store.get_schema_version(_NAME)
        for migration in MIGRATIONS:
            if migration.version <= current:
                continue
            for sql in migration.statements:
                await connection.execute(sql.format(schema=_schema(schema_name)))
            await store.set_schema(
                _NAME, {"schema_version": migration.version}, expected_version=current
            )
            current = migration.version
            applied.append(migration.version)
    return tuple(applied)
