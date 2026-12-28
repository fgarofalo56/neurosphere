"""PostgreSQL analytics adapter: ``SqlAnalytics`` over ``PostgresDialect`` (PRP-95 item 6)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Annotated, Any, Final

from pydantic import BaseModel, ConfigDict, Field, StrictStr, ValidationError

from neurosphere_core.analytics.base.enforcement import SqlExecutor
from neurosphere_core.analytics.base.models import Cloud
from neurosphere_core.analytics.base.sql_adapter import SqlAnalytics
from neurosphere_core.analytics.base.stub import (
    AggregateShim,
    ContinuousPercentileWindow,
    RewriteRule,
    Shim,
    decimal_cost_shim,
)
from neurosphere_core.analytics.postgres.dialect import PostgresDialect
from neurosphere_core.analytics.postgres.migrations import SCHEMA_PATTERN
from neurosphere_core.errors import InvalidSchemaError

__all__ = ["BACKEND", "PostgresAnalytics", "PostgresAnalyticsConfig", "create_adapter"]

BACKEND: Final = "postgres"


class PostgresAnalyticsConfig(BaseModel):
    """No host, user or password: the connection pool is injected."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    cloud: Cloud
    region: Annotated[StrictStr, Field(pattern=r"^[a-z][a-z0-9-]{1,39}$")]
    schema_name: Annotated[StrictStr, Field(pattern=SCHEMA_PATTERN)] = "analytics"


def sqlite_shims() -> tuple[Shim, ...]:
    """Shims that run PostgreSQL-shaped SQL on the stub. Test-only; the container run is the
    evidence for the real engine."""
    dialect = Shim(
        name="postgres-dialect",
        description=(
            "rewrites $n markers to ?, date_trunc to ISO-text slicing and the percentile_cont "
            "ordered-set aggregate to an emulated continuous percentile"
        ),
        rules=(
            RewriteRule("positional-markers", r"\$\d+\b", "?"),
            RewriteRule(
                "date-trunc-hour",
                r"date_trunc\('hour', (\"[a-z_]+\"), 'UTC'\)",
                r"(SUBSTR(\1, 1, 13) || ':00:00.000000Z')",
            ),
            RewriteRule(
                "date-trunc-day",
                r"date_trunc\('day', (\"[a-z_]+\"), 'UTC'\)",
                r"(SUBSTR(\1, 1, 10) || 'T00:00:00.000000Z')",
            ),
            RewriteRule(
                "percentile-cont",
                r"percentile_cont\(([0-9.]+)\) WITHIN GROUP \(ORDER BY (\"[a-z_]+\")\)",
                r"NS_PG_PERCENTILE(\2, \1)",
            ),
        ),
        aggregates=(AggregateShim("NS_PG_PERCENTILE", 2, ContinuousPercentileWindow),),
    )
    return (dialect, decimal_cost_shim())


class PostgresAnalytics(SqlAnalytics):
    def __init__(
        self, config: PostgresAnalyticsConfig, *, executor: SqlExecutor, platform: str = "azure"
    ) -> None:
        super().__init__(
            backend=BACKEND,
            cloud=config.cloud,
            dialect=PostgresDialect(),
            executor=executor,
            schema=config.schema_name,
        )
        self.config = config
        #: The ``NS_PLATFORM`` the matrix was checked for (the dashboard badge re-checks it).
        self.platform = platform


def create_adapter(
    *,
    cloud: str,
    region: str,
    config: Mapping[str, Any],
    executor: object | None,
) -> PostgresAnalytics:
    """Registry entry point. ``executor`` is required: the pool is the caller's."""
    if executor is None:
        raise InvalidSchemaError(
            "the postgres adapter needs an injected SqlExecutor", reason="postgres_executor"
        )
    for key, requested in (("cloud", cloud), ("region", region)):
        if key in config and config[key] != requested:
            raise InvalidSchemaError(f"config {key} differs from the request", reason=key)
    try:
        validated = PostgresAnalyticsConfig.model_validate(
            {**config, "cloud": cloud, "region": region}
        )
    except ValidationError as exc:
        fields = sorted({".".join(str(p) for p in e["loc"]) or "config" for e in exc.errors()})
        raise InvalidSchemaError(
            "invalid postgres config: " + ", ".join(fields), reason="postgres_config"
        ) from None
    return PostgresAnalytics(validated, executor=executor)  # type: ignore[arg-type]
