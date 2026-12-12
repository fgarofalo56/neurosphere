"""Shared fixtures of the ``portable`` conformance suites (PRP-89 clarification 19).

Start the database with ``docker compose -f infra/compose/portable/postgres.yml up -d --wait``.

* ``pg_settings``: settings of a schema that is unique to this session, with every migration
  applied. It is dropped at the end.
* ``pg_database``: a ``PgDatabase`` on that schema for one test (pools are bound to one loop).
* ``pg_scratch_database``: a ``PgDatabase`` on a schema that does not exist yet, for one test.

Tests share the session schema, so each test uses its own customer, principal or chain ids.

``NS_PORTABLE_POSTGRES_{HOST,PORT,USER,PASSWORD,DATABASE}`` point at another server. Without a
database the tests skip, unless ``NS_PORTABLE_POSTGRES_REQUIRED=1``: then they fail, so CI can
never pass by skipping.
"""

from __future__ import annotations

import asyncio
import os
import socket
import uuid
from collections.abc import AsyncIterator, Iterator

import pytest
from neurosphere_adapters_postgres.pool import PgDatabase
from neurosphere_adapters_postgres.schema import apply_migrations
from neurosphere_adapters_postgres.settings import PostgresSettings
from pydantic import SecretStr

_PREFIX = "NS_PORTABLE_POSTGRES_"
_START = "docker compose -f infra/compose/portable/postgres.yml up -d --wait"


def _option(name: str, default: str) -> str:
    return os.environ.get(_PREFIX + name) or default


def _require_database(host: str, port: int) -> None:
    try:
        socket.create_connection((host, port), timeout=3).close()
    except OSError:
        message = f"no PostgreSQL at {host}:{port}; start it with: {_START}"
        if _option("REQUIRED", "0") not in ("0", "false"):
            pytest.fail(message, pytrace=False)
        pytest.skip(message)


def _settings() -> PostgresSettings:
    host, port = _option("HOST", "127.0.0.1"), int(_option("PORT", "55432"))
    _require_database(host, port)
    return PostgresSettings(
        environment="local",
        host=host,
        port=port,
        database=_option("DATABASE", "postgres"),
        user=_option("USER", "postgres"),
        auth="password",
        password=SecretStr(_option("PASSWORD", "postgres")),
        db_schema=f"ns_test_{uuid.uuid4().hex[:12]}",
        pool_max=25,
    )


async def _drop_schema(settings: PostgresSettings) -> None:
    db = PgDatabase(settings)
    try:
        async with db.connection() as connection:
            await connection.execute(f'DROP SCHEMA IF EXISTS "{settings.db_schema}" CASCADE')
    finally:
        await db.close()


async def _migrate(settings: PostgresSettings) -> None:
    db = PgDatabase(settings)
    try:
        await apply_migrations(db)
    finally:
        await db.close()


@pytest.fixture(scope="session")
def pg_settings() -> Iterator[PostgresSettings]:
    settings = _settings()
    try:
        asyncio.run(_migrate(settings))
        yield settings
    finally:
        asyncio.run(_drop_schema(settings))


@pytest.fixture
async def pg_database(pg_settings: PostgresSettings) -> AsyncIterator[PgDatabase]:
    db = PgDatabase(pg_settings)
    try:
        yield db
    finally:
        await db.close()


@pytest.fixture
async def pg_scratch_database() -> AsyncIterator[PgDatabase]:
    settings = _settings()
    db = PgDatabase(settings)
    try:
        yield db
    finally:
        await db.close()
        await _drop_schema(settings)
