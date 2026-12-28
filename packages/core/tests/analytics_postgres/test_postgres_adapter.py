"""PRP-95 criteria 7 and 8 without a server: statements, gating, accounting, neutral tokens."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, NoReturn

import pytest
from neurosphere_core.analytics.base import (
    Aggregation,
    BudgetBreach,
    Dimension,
    ExecutionLimits,
    ExecutionOutcome,
    FilterClause,
    FilterOp,
    Metric,
    Statement,
    create_adapter,
    list_backends,
)
from neurosphere_core.analytics.databricks import create_databricks_executor
from neurosphere_core.analytics.fixture import make_request, make_scope
from neurosphere_core.analytics.postgres import (
    PostgresAnalytics,
    PostgresExecutorError,
    PostgresStatementExecutor,
)
from neurosphere_core.errors import CapabilityUnavailableError, InvalidSchemaError

LIMITS = ExecutionLimits(max_rows_scanned=10, max_cost_units=Decimal(1))


class _Recorder:
    def __init__(self) -> None:
        self.statements: list[Statement] = []

    async def execute(self, statement: Statement, *, limits: ExecutionLimits) -> ExecutionOutcome:
        self.statements.append(statement)
        return ExecutionOutcome(rows=(), rows_scanned=0, cost_units=Decimal(0))


async def test_statements_are_fixed_text_with_every_value_bound() -> None:
    recorder = _Recorder()
    adapter = create_adapter(
        "postgres", cloud="commercial", region="us-east-1", platform="aws", executor=recorder
    )
    hostile = "gpt-or=1"  # the contract already refuses quotes and spaces
    await adapter.aggregate(
        make_request(
            Metric.DURATION_MS,
            Aggregation.APPROX_QUANTILE,
            quantile=0.95,
            group_by=(Dimension.MODEL,),
            filters=(FilterClause(field=Dimension.MODEL, op=FilterOp.EQ, values=(hostile,)),),
        ),
        scope=make_scope(),
    )
    (statement,) = recorder.statements
    assert statement.sql.startswith('SELECT "model", percentile_cont(0.95) WITHIN GROUP')
    assert 'FROM "analytics"."ns_analytics_events" WHERE' in statement.sql
    assert hostile not in statement.sql and hostile in statement.params
    assert "'" not in statement.sql
    assert sum(isinstance(p, datetime) for p in statement.params) == 2


@pytest.mark.parametrize(
    ("platform", "region", "supported"),
    [
        ("aws", "us-east-1", True),
        ("gcp", "us-central1", True),
        ("kubernetes", "us-east-1", False),
        ("azure", "eastus2", False),
    ],
)
def test_the_matrix_gates_postgres(platform: str, region: str, supported: bool) -> None:
    listed = {
        b.name: b for b in list_backends(cloud="commercial", region=region, platform=platform)
    }
    if platform == "azure":
        assert "postgres" not in listed  # the Azure listing is unchanged
    else:
        assert (listed["postgres"].status == "supported") is supported
        assert listed["fabric"].reason_code == "platform_not_supported"
    if not supported:
        with pytest.raises(CapabilityUnavailableError) as refusal:
            create_adapter(
                "postgres",
                cloud="commercial",
                region=region,
                platform=platform,
                executor=_Recorder(),
            )
        assert refusal.value.reason == "not_verified"


def test_government_and_bad_schema_are_refused() -> None:
    with pytest.raises(CapabilityUnavailableError):
        create_adapter("postgres", cloud="government", region="usgovvirginia", executor=_Recorder())
    with pytest.raises(InvalidSchemaError, match="schema_name"):
        create_adapter(
            "postgres",
            cloud="commercial",
            region="us-east-1",
            platform="aws",
            config={"schema_name": 'x"; DROP SCHEMA y'},
            executor=_Recorder(),
        )
    adapter = create_adapter(
        "postgres", cloud="commercial", region="us-east-1", platform="aws", executor=_Recorder()
    )
    assert isinstance(adapter, PostgresAnalytics) and adapter.platform == "aws"


class _Pool:
    def __init__(self, rows: list[tuple[Any, ...]] | Exception) -> None:
        self.rows = rows
        self.log: list[str] = []

    @asynccontextmanager
    async def acquire(self) -> AsyncIterator[_Pool]:
        yield self

    @asynccontextmanager
    async def transaction(self, *, readonly: bool) -> AsyncIterator[None]:
        self.log.append(f"readonly={readonly}")
        yield

    async def execute(self, query: str, *args: object) -> None:
        self.log.append(f"{query} {args}")

    async def fetch(self, query: str, *args: object) -> list[tuple[Any, ...]]:
        if isinstance(self.rows, Exception):
            raise self.rows
        return self.rows


def _over(pool: _Pool) -> PostgresStatementExecutor:
    async def factory() -> _Pool:
        return pool

    return PostgresStatementExecutor(factory, statement_timeout_ms=1234)


async def test_executor_is_read_only_counts_matched_rows_and_enforces_the_limit() -> None:
    pool = _Pool([("a", 5, 6, 6), ("b", 1, 4, 4)])
    outcome = await _over(pool).execute(Statement("SELECT", ()), limits=LIMITS)
    assert (outcome.rows_scanned, outcome.cost_units) == (10, Decimal(0))
    assert pool.log[0] == "readonly=True" and "'1234'" in pool.log[1]
    with pytest.raises(BudgetBreach):
        await _over(_Pool([("a", 5, 11, 11)])).execute(Statement("SELECT", ()), limits=LIMITS)


async def test_executor_errors_name_no_query_or_value() -> None:
    class _DriverError(Exception):
        sqlstate = "42P01"

    class _CancelledByTimeoutError(Exception):
        sqlstate = "57014"

    with pytest.raises(PostgresExecutorError) as info:
        await _over(_Pool(_DriverError("relation secret_table canary"))).execute(
            Statement("SELECT canary", ("value-canary",)), limits=LIMITS
        )
    assert "canary" not in str(info.value) and "42P01" in str(info.value)
    with pytest.raises(BudgetBreach):
        await _over(_Pool(_CancelledByTimeoutError())).execute(
            Statement("SELECT", ()), limits=LIMITS
        )


def test_the_package_imports_no_driver() -> None:
    package = Path(__file__).resolve().parents[2] / "neurosphere_core/analytics/postgres"
    for source in package.glob("*.py"):
        assert "import asyncpg" not in source.read_text(encoding="utf-8"), source.name


async def test_databricks_with_a_token_provider_builds_no_azure_credential(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import azure.identity.aio

    def refuse(*_a: Any, **_k: Any) -> NoReturn:
        raise AssertionError("an Azure credential was constructed")

    monkeypatch.setattr(azure.identity.aio, "DefaultAzureCredential", refuse)
    from neurosphere_core.platform.azure import databricks

    monkeypatch.setattr(databricks, "DefaultAzureCredential", refuse)

    async def token() -> str:
        return "neutral"

    executor, close = create_databricks_executor(
        host="adb-1.7.azuredatabricks.net",
        warehouse_id="0123456789abcdef",
        token_provider=token,
    )
    assert await executor._headers() == {"Authorization": "Bearer neutral"}  # pyright: ignore[reportPrivateUsage]
    await asyncio.wait_for(close(), 5)
    with pytest.raises(AssertionError, match="constructed"):
        create_databricks_executor(
            host="adb-1.7.azuredatabricks.net", warehouse_id="0123456789abcdef"
        )
