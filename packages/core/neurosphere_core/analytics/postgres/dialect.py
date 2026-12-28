"""PostgreSQL SQL dialect for the shared renderer (PRP-95 item 6).

Sources (PostgreSQL 18 manual, observed 2026-12-28):

* positional parameters ``$n``: https://www.postgresql.org/docs/18/sql-prepare.html
* ``percentile_cont(fraction) WITHIN GROUP (ORDER BY x)``, double precision or interval, with
  interpolation: https://www.postgresql.org/docs/18/functions-aggregate.html
* ``date_trunc(field, source, time_zone)``:
  https://www.postgresql.org/docs/18/functions-datetime.html

A ``numeric`` column (cost) is converted to double precision by ``percentile_cont``, so a cost
quantile is approximate, like every engine's quantile here; sums, minima and maxima stay exact.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

from neurosphere_core.analytics.base.dialect import Dialect
from neurosphere_core.analytics.base.models import Granularity

__all__ = ["PostgresDialect"]


class PostgresDialect:
    name = "postgresql"

    def placeholder(self, index: int) -> str:
        return f"${int(index)}"

    def quote_identifier(self, name: str) -> str:
        return '"' + name.replace('"', '""') + '"'

    def select_prefix(self, limit: int) -> str:
        return ""

    def limit_suffix(self, limit: int) -> str:
        return f" LIMIT {int(limit)}"

    def approx_quantile(self, column_sql: str, q: Decimal) -> str:
        return f"percentile_cont({q}) WITHIN GROUP (ORDER BY {column_sql})"

    def time_bucket(self, column_sql: str, granularity: Granularity) -> str:
        unit = "hour" if granularity is Granularity.HOUR else "day"
        return f"date_trunc('{unit}', {column_sql}, 'UTC')"

    def timestamp_param(self, value: datetime) -> object:
        return value.astimezone(UTC)


_: Dialect = PostgresDialect()
