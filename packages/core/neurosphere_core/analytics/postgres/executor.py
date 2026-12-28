"""``PostgresStatementExecutor``: a ``SqlExecutor`` over an injected connection pool.

This module imports no database driver: the pool is the caller's (``asyncpg``-shaped:
``acquire()``, ``transaction(readonly=True)``, ``execute``, ``fetch``). Every statement runs in
a read-only transaction with a server-side ``statement_timeout``; cancelling the awaiting task
cancels the query (the driver does that). Errors carry the exception class or SQLSTATE only,
never query text, values or connection details.

Accounting, a documented gap: PostgreSQL reports no rows scanned through this API, so
``rows_scanned`` is the number of rows that passed the filters (the sum of the per-group
``COUNT(*)``), checked after the statement finishes, and ``cost_units`` is 0.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from decimal import Decimal
from typing import Any, Final, Protocol

from neurosphere_core.analytics.base.dialect import Statement
from neurosphere_core.analytics.base.enforcement import (
    BudgetBreach,
    ExecutionLimits,
    ExecutionOutcome,
)

__all__ = [
    "DEFAULT_STATEMENT_TIMEOUT_MS",
    "PoolFactory",
    "PostgresExecutorError",
    "PostgresStatementExecutor",
]

DEFAULT_STATEMENT_TIMEOUT_MS: Final = 30_000
_QUERY_CANCELED: Final = "57014"  # statement_timeout


class PostgresConnection(Protocol):
    def transaction(self, *, readonly: bool) -> AbstractAsyncContextManager[object]: ...

    async def execute(self, query: str, *args: object) -> object: ...

    async def fetch(self, query: str, *args: object) -> Any: ...


class PostgresPool(Protocol):
    def acquire(self) -> AbstractAsyncContextManager[PostgresConnection]: ...


PoolFactory = Callable[[], Awaitable[Any]]


class PostgresExecutorError(RuntimeError):
    """A statement failed. The message never carries query text, values or credentials."""


class PostgresStatementExecutor:
    def __init__(
        self,
        pool_factory: PoolFactory,
        *,
        statement_timeout_ms: int = DEFAULT_STATEMENT_TIMEOUT_MS,
    ) -> None:
        if statement_timeout_ms <= 0:
            raise ValueError("statement_timeout_ms must be positive")
        self._factory = pool_factory
        self._timeout_ms = int(statement_timeout_ms)
        self._pool: PostgresPool | None = None
        self._lock = asyncio.Lock()

    async def _acquire_pool(self) -> PostgresPool:
        async with self._lock:
            pool: PostgresPool = self._pool if self._pool is not None else await self._factory()
            self._pool = pool
            return pool

    async def execute(self, statement: Statement, *, limits: ExecutionLimits) -> ExecutionOutcome:
        try:
            pool = await self._acquire_pool()
            async with pool.acquire() as connection, connection.transaction(readonly=True):
                await connection.execute(
                    "SELECT set_config('statement_timeout', $1, true)", str(self._timeout_ms)
                )
                records = await connection.fetch(statement.sql, *statement.params)
        except Exception as exc:
            state = getattr(exc, "sqlstate", None)
            if state == _QUERY_CANCELED:
                raise BudgetBreach("time_budget_exceeded") from None
            raise PostgresExecutorError(
                f"postgres statement failed ({type(exc).__name__}, SQLSTATE {state or 'none'})"
            ) from None
        rows = tuple(tuple(r) for r in records)
        # Aggregate layout ends value, COUNT(*), COUNT(column); a probe has one column.
        scanned = sum(int(str(r[-2])) for r in rows) if rows and len(rows[0]) >= 3 else len(rows)
        if scanned > limits.max_rows_scanned:
            raise BudgetBreach("rows_scanned_budget_exceeded")
        return ExecutionOutcome(rows=rows, rows_scanned=scanned, cost_units=Decimal(0))
