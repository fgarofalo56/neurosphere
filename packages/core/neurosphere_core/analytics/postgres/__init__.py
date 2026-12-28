"""PostgreSQL analytics adapter for portable targets (PRP-95 item 6). Imports no driver."""

from neurosphere_core.analytics.postgres.adapter import (
    PostgresAnalytics,
    PostgresAnalyticsConfig,
    create_adapter,
    sqlite_shims,
)
from neurosphere_core.analytics.postgres.dialect import PostgresDialect
from neurosphere_core.analytics.postgres.executor import (
    PostgresExecutorError,
    PostgresStatementExecutor,
)
from neurosphere_core.analytics.postgres.migrations import (
    MIGRATIONS,
    PostgresAnalyticsSchemaStore,
    apply_migrations,
)

__all__ = [
    "MIGRATIONS",
    "PostgresAnalytics",
    "PostgresAnalyticsConfig",
    "PostgresAnalyticsSchemaStore",
    "PostgresDialect",
    "PostgresExecutorError",
    "PostgresStatementExecutor",
    "apply_migrations",
    "create_adapter",
    "sqlite_shims",
]
