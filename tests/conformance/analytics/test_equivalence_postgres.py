"""PostgreSQL analytics against a container, the fixture adapter as oracle (PRP-95 item 6).

``python scripts/portable/run_conformance.py --backend postgres`` runs this with the fragment of
PRP-89. Synthetic data only, in a schema of its own that is dropped at the end.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator
from typing import Any

import asyncpg
import pytest
from neurosphere_adapters_postgres.settings import PostgresSettings
from neurosphere_core.analytics.base import (
    Cloud,
    ExecutionLimits,
    Statement,
    compare_results,
)
from neurosphere_core.analytics.base.enforcement import BudgetBreach, limits_for
from neurosphere_core.analytics.fixture import (
    FixtureAnalytics,
    build_dataset,
    equivalence_cases,
    make_request,
    make_scope,
)
from neurosphere_core.analytics.postgres import (
    PostgresAnalyticsSchemaStore,
    PostgresExecutorError,
    PostgresStatementExecutor,
    apply_migrations,
    create_adapter,
)
from neurosphere_core.errors import StaleVersionError

pytestmark = pytest.mark.portable

_REGION = {"commercial": "us-east-1", "government": "usgovvirginia"}


@pytest.fixture
async def analytics(pg_settings: PostgresSettings) -> AsyncIterator[tuple[Any, str]]:
    """A pool and a freshly migrated schema holding both clouds' synthetic datasets."""
    assert pg_settings.password is not None
    pool: Any = await asyncpg.create_pool(
        host=pg_settings.host,
        port=pg_settings.port,
        user=pg_settings.user,
        password=pg_settings.password.get_secret_value(),
        database=pg_settings.database,
        min_size=1,
        max_size=2,
    )
    schema = f"ns_analytics_{uuid.uuid4().hex[:10]}"
    try:
        async with pool.acquire() as connection:
            assert await apply_migrations(connection, schema_name=schema) == (1,)
            assert await apply_migrations(connection, schema_name=schema) == ()
            clouds: tuple[Cloud, ...] = ("commercial", "government")
            for cloud in clouds:
                records = build_dataset(cloud)
                columns = list(type(records[0]).model_fields)
                await connection.copy_records_to_table(
                    "ns_analytics_events",
                    schema_name=schema,
                    columns=columns,
                    records=[tuple(getattr(r, c) for c in columns) for r in records],
                )
        yield pool, schema
    finally:
        async with pool.acquire() as connection:
            await connection.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
        await pool.close()


def _executor(pool: Any, **kwargs: Any) -> PostgresStatementExecutor:
    async def factory() -> Any:
        return pool

    return PostgresStatementExecutor(factory, **kwargs)


@pytest.mark.parametrize("cloud", ["commercial", "government"])
async def test_every_equivalence_case_matches_the_fixture(
    analytics: tuple[Any, str], cloud: Cloud
) -> None:
    pool, schema = analytics
    adapter = create_adapter(
        cloud=cloud,
        region=_REGION[cloud],
        config={"schema_name": schema},
        executor=_executor(pool),
    )
    oracle = FixtureAnalytics(build_dataset(cloud), cloud=cloud, sandbox=True)
    scope = make_scope(cloud)
    for name, request in equivalence_cases(cloud):
        expected = await oracle.aggregate(request, scope=scope)
        actual = await adapter.aggregate(request, scope=scope)
        assert expected.rows, name
        assert compare_results(expected, actual) == [], name


async def test_the_comparison_fails_an_adapter_that_reads_another_scope(
    analytics: tuple[Any, str],
) -> None:
    pool, schema = analytics
    adapter = create_adapter(
        cloud="commercial",
        region="us-east-1",
        config={"schema_name": schema},
        executor=_executor(pool),
    )
    oracle = FixtureAnalytics(build_dataset("commercial"), cloud="commercial", sandbox=True)
    request = make_request()
    expected = await oracle.aggregate(request, scope=make_scope(domains=("retail",)))
    actual = await adapter.aggregate(request, scope=make_scope())
    assert compare_results(expected, actual) != []


async def test_statements_are_read_only_and_time_bounded(analytics: tuple[Any, str]) -> None:
    pool, schema = analytics
    limits: ExecutionLimits = limits_for(make_request().budget)
    with pytest.raises(PostgresExecutorError, match="25006") as write:
        await _executor(pool).execute(
            Statement(f'DELETE FROM "{schema}"."ns_analytics_events"', ()), limits=limits
        )
    assert schema not in str(write.value)
    with pytest.raises(BudgetBreach):
        await _executor(pool, statement_timeout_ms=50).execute(
            Statement("SELECT pg_sleep(5)", ()), limits=limits
        )


async def test_cancelling_the_task_aborts_the_statement(analytics: tuple[Any, str]) -> None:
    pool, _schema = analytics
    marker = f"ns-cancel-{uuid.uuid4().hex}"
    limits = limits_for(make_request().budget)
    task = asyncio.create_task(
        _executor(pool).execute(Statement(f"SELECT pg_sleep(30) -- {marker}", ()), limits=limits)
    )
    running = (
        "SELECT count(*) FROM pg_stat_activity "
        "WHERE state = 'active' AND query LIKE '%' || $1 AND pid <> pg_backend_pid()"
    )
    async with pool.acquire() as connection:
        async with asyncio.timeout(10):
            while await connection.fetchval(running, marker) == 0:  # noqa: ASYNC110 - polls the server
                await asyncio.sleep(0.05)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            while await connection.fetchval(running, marker) != 0:  # noqa: ASYNC110 - polls the server
                await asyncio.sleep(0.05)


async def test_schema_store_refuses_a_stale_version(analytics: tuple[Any, str]) -> None:
    pool, schema = analytics
    async with pool.acquire() as connection:
        store = PostgresAnalyticsSchemaStore(connection, schema_name=schema)
        assert await store.get_schema("analytics") == {"schema_version": 1}
        with pytest.raises(StaleVersionError):
            await store.set_schema("analytics", {"schema_version": 3}, expected_version=2)
        with pytest.raises(StaleVersionError):
            await store.set_schema("analytics", {"schema_version": 1}, expected_version=0)
        await store.set_schema("analytics", {"schema_version": 2}, expected_version=1)
        assert await store.get_schema_version("analytics") == 2
