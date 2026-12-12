"""``TtlSweeper``: deletes expired rows in small batches.

Reads already treat an expired row as absent, so the sweeper only reclaims space and its timing
never changes behaviour. Each tick deletes at most ``batch_size`` rows per table that has a TTL.
Rows another sweeper or a writer holds are skipped, so several replicas can run one each.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Iterable
from typing import TYPE_CHECKING, Final

from neurosphere_core.errors import NeuroSphereError

from neurosphere_adapters_postgres.schema.tables import PgTable, declared_tables

if TYPE_CHECKING:
    from neurosphere_adapters_postgres.pool import PgDatabase

__all__ = ["DEFAULT_BATCH_SIZE", "DEFAULT_INTERVAL_SECONDS", "TtlSweeper"]

DEFAULT_BATCH_SIZE: Final = 500
DEFAULT_INTERVAL_SECONDS: Final = 60.0

_log = logging.getLogger(__name__)


def _sweep_sql(table: PgTable) -> str:
    # MATERIALIZED: the LIMIT must be evaluated once, not per joined row. The expiry is checked
    # again on the row being deleted, so a row that was taken over in between survives.
    return (
        f'WITH doomed AS MATERIALIZED (SELECT t.ctid FROM "{table.name}" AS t'  # noqa: S608
        ' WHERE t."expires_at" <= statement_timestamp() ORDER BY t."expires_at"'
        " LIMIT $1::bigint FOR UPDATE SKIP LOCKED),"
        f' gone AS (DELETE FROM "{table.name}" AS t USING doomed WHERE t.ctid = doomed.ctid'
        ' AND t."expires_at" <= statement_timestamp() RETURNING 1)'
        " SELECT count(*) FROM gone"
    )


class TtlSweeper:
    """``start`` runs ticks in the background of the current loop; ``close`` stops them."""

    def __init__(
        self,
        db: PgDatabase,
        *,
        tables: Iterable[PgTable] | None = None,
        batch_size: int = DEFAULT_BATCH_SIZE,
        interval_seconds: float = DEFAULT_INTERVAL_SECONDS,
    ) -> None:
        if batch_size < 1 or interval_seconds <= 0:
            raise ValueError("batch_size and interval_seconds must be positive")
        chosen = declared_tables() if tables is None else tuple(tables)
        self._statements = {t.name: _sweep_sql(t) for t in chosen if t.ttl}
        self._db = db
        self._batch_size = batch_size
        self._interval = interval_seconds
        self._task: asyncio.Task[None] | None = None

    async def tick(self) -> dict[str, int]:
        """Sweep every table once and return the rows deleted per table.

        A table that fails does not stop the others; the first failure is raised at the end.
        """
        deleted: dict[str, int] = {}
        failure: NeuroSphereError | None = None
        for name, sql in self._statements.items():
            try:
                async with self._db.connection() as connection:
                    deleted[name] = await connection.fetchval(sql, self._batch_size)
            except NeuroSphereError as exc:
                failure = failure or exc
        if failure is not None:
            raise failure
        return deleted

    async def _run(self) -> None:
        while True:
            try:
                await self.tick()
            except NeuroSphereError as exc:
                _log.warning("TTL sweep failed: %s", exc.reason or exc.code)
            except Exception as exc:  # a sweeper that died silently would go unnoticed
                _log.error("TTL sweep failed: %s", type(exc).__name__)
            await asyncio.sleep(self._interval)

    def start(self) -> None:
        """Start the background loop. Needs a running event loop; a second call does nothing."""
        if self._task is None or self._task.done():
            self._task = asyncio.get_running_loop().create_task(self._run(), name="pg-ttl-sweeper")

    async def stop(self) -> None:
        """Stop and wait for the background loop. Safe to repeat."""
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def close(self) -> None:
        """``stop`` under the name ``ClientLifetime`` expects."""
        await self.stop()
