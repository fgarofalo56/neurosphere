"""What the PostgreSQL catalog backend sends, without a database (plain pytest).

A recording stand-in for ``PgDatabase`` shows that every statement binds the document type, the
cloud, the customer and the domain membership, that hostile values only ever travel as parameters,
and that an empty scope runs no statement at all.
"""

from __future__ import annotations

import socket
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import pytest
from neurosphere_adapters_postgres.foundation.catalog import PostgresDocBackend
from neurosphere_adapters_postgres.pool import PgDatabase
from neurosphere_adapters_postgres.settings import PostgresSettings
from neurosphere_core.catalog.repo.backend import Query, ScopeFilter
from neurosphere_core.errors import DependencyTransientError, InvalidSchemaError
from pydantic import SecretStr


class _Connection:
    def __init__(self, log: list[tuple[str, tuple[Any, ...]]]) -> None:
        self._log = log

    async def fetch(self, sql: str, *args: Any) -> list[Any]:
        self._log.append((sql, args))
        return []


class _RecordingDatabase:
    def __init__(self) -> None:
        self.log: list[tuple[str, tuple[Any, ...]]] = []

    @asynccontextmanager
    async def connection(self) -> AsyncIterator[_Connection]:
        yield _Connection(self.log)


def _backend() -> tuple[PostgresDocBackend, _RecordingDatabase]:
    db = _RecordingDatabase()
    return PostgresDocBackend(db), db  # type: ignore[arg-type]


async def test_query_binds_type_cloud_customer_domain_and_partition() -> None:
    backend, db = _backend()
    scope = ScopeFilter("commercial", "cust-1", ("dom-1", "dom-2", "dom-1"))
    await backend.query(Query("edge", scope, 5, eq=(("ref", "r1"),), order="ref", after="r0"))
    (sql, args), *rest = db.log
    assert not rest
    assert '"domain"' in sql and "unnest" in sql  # partition columns are bound
    flat = repr(args)
    for expected in ("edge", "commercial", "cust-1", "r1", "r0"):
        assert expected in flat
    assert ["dom-1", "dom-2"] in [a for a in args if isinstance(a, list)]  # partition values
    assert any(a == ["dom-1", "dom-2"] or a == ['"dom-1"', '"dom-2"'] for a in args)
    assert "domain_id" in sql  # membership on the scope field, besides the partition
    assert "customer_id" in sql and "cloud" in sql and "doc_type" in sql


async def test_unscoped_domain_query_is_bound_to_cloud_and_customer() -> None:
    backend, db = _backend()
    await backend.query(Query("entity", ScopeFilter("commercial", "cust-1", None), 1))
    ((sql, args),) = db.log
    assert "unnest" not in sql and "domain_id" not in sql
    assert "customer_id" in sql and "cloud" in sql
    assert "cust-1" in repr(args) and "commercial" in repr(args) and "entity" in repr(args)


async def test_empty_domain_scope_runs_no_statement() -> None:
    backend, db = _backend()
    assert await backend.query(Query("entity", ScopeFilter("commercial", "cust-1", ()), 5)) == []
    assert db.log == []


async def test_hostile_values_travel_as_parameters_only() -> None:
    backend, db = _backend()
    hostile = "x'; DROP TABLE catalog; --"
    scope = ScopeFilter("commercial", hostile, (hostile,))
    await backend.query(Query("entity", scope, 5, eq=(("ref", hostile),), after=None))
    ((sql, args),) = db.log
    assert "DROP TABLE" not in sql
    assert hostile in repr(args)


async def test_hostile_field_name_is_refused_before_any_statement() -> None:
    backend, db = _backend()
    scope = ScopeFilter("commercial", "cust-1", ("dom-1",))
    with pytest.raises(ValueError, match="allowlisted"):
        await backend.query(Query("entity", scope, 5, eq=(("ref; DROP TABLE catalog", "x"),)))  # type: ignore[arg-type]
    assert db.log == []


@pytest.mark.parametrize(
    "patch",
    [
        {"domain": "other"},  # domain differs from domain_id
        {"domain": None},
        {"tenant": "someone-else"},  # hierarchical shape: tenant differs from customer_id
    ],
)
async def test_document_whose_scope_fields_disagree_is_refused(patch: dict[str, Any]) -> None:
    backend, db = _backend()
    doc = {
        "id": "entity:e1",
        "doc_type": "entity",
        "cloud": "commercial",
        "customer_id": "cust-1",
        "domain_id": "dom-1",
        "domain": "dom-1",
        **patch,
    }
    with pytest.raises(InvalidSchemaError):
        await backend.insert(doc)
    with pytest.raises(InvalidSchemaError):
        await backend.replace(doc, "etag")
    assert db.log == []


async def test_store_outage_is_a_transient_dependency_error() -> None:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]  # closed again on leaving the block: nothing listens
    settings = PostgresSettings(
        environment="local",
        host="127.0.0.1",
        port=port,
        database="postgres",
        user="postgres",
        auth="password",
        password=SecretStr("postgres"),
        db_schema="ns_unused",
    )
    db = PgDatabase(settings)
    try:
        backend = PostgresDocBackend(db)
        with pytest.raises(DependencyTransientError):
            await backend.query(Query("entity", ScopeFilter("commercial", "cust-1", None), 1))
    finally:
        await db.close()
