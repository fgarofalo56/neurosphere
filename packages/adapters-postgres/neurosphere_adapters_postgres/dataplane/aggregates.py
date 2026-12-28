"""``AggregateStore`` on the ``aggregates`` table (partition ``customer_id``).

Three document types share the table, told apart by ``doc_type``: ``aggregate``, ``contribution``
and ``status``, as in ``CosmosAggregateStore``. Selection, bounds and ordering come from the
shared functions of ``neurosphere_core.aggregates.store``. Unlike Cosmos, ``replace_bucket`` is
one transaction: a reader never sees half a bucket.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime
from typing import Final

from neurosphere_core.aggregates.models import (
    AGGREGATE_ADAPTER,
    AggregateDoc,
    AggregateStatus,
    AggregateWindow,
    Contribution,
    Grain,
    Metric,
    QueryResult,
    format_bucket,
)
from neurosphere_core.aggregates.store import (
    bounded_keys,
    pick_latest,
    pick_newest,
    select_series,
    validate_query,
    validate_subject_window,
)
from neurosphere_core.aggregates.subject import KEYS_PER_QUERY, SubjectKind, SubjectLookup
from neurosphere_core.errors import NotFoundError

from neurosphere_adapters_postgres.collection import (
    MAX_QUERY_LIMIT,
    Partition,
    PgCollection,
    PgQuery,
    Scalar,
)
from neurosphere_adapters_postgres.dataplane.common import body_of, pages
from neurosphere_adapters_postgres.pool import PgDatabase

__all__ = ["AGGREGATES_CONTAINER", "PgAggregateStore"]

AGGREGATES_CONTAINER: Final = "aggregates"
_STATUS_ID: Final = "status"
_FIELDS: Final = (
    "id",
    "doc_type",
    "domain_id",
    "metric",
    "grain",
    "bucket_start",
    "occurred_at",
    "subject_kind",
    "series_key",
)


def _partition(customer_id: str) -> Partition:
    return {"customer_id": customer_id}


class PgAggregateStore:
    def __init__(self, db: PgDatabase) -> None:
        self._rows = PgCollection(db, AGGREGATES_CONTAINER, fields=_FIELDS)

    async def _docs(
        self,
        customer_id: str,
        eq: tuple[tuple[str, Scalar], ...],
        window: AggregateWindow,
        any_of: tuple[tuple[str, tuple[str | int | bool, ...]], ...] = (),
    ) -> list[AggregateDoc]:
        found = pages(
            self._rows,
            _partition(customer_id),
            eq=(("doc_type", "aggregate"), *eq),
            any_of=any_of,
            compare=(
                ("bucket_start", ">=", format_bucket(window.start)),
                ("bucket_start", "<", format_bucket(window.end)),
            ),
        )
        return [AGGREGATE_ADAPTER.validate_python(body_of(doc)) async for doc in found]

    # ---- read side

    async def query(
        self,
        customer_id: str,
        domain_id: str,
        metric: Metric,
        grain: Grain,
        window: AggregateWindow,
        *,
        max_series: int,
        max_points: int,
    ) -> QueryResult:
        validate_query(grain, window, max_series, max_points)
        docs = await self._docs(
            customer_id,
            (("domain_id", domain_id), ("metric", metric), ("grain", grain)),
            window,
        )
        return select_series(docs, max_series, max_points)

    async def latest_subject_points(
        self,
        customer_id: str,
        domain_id: str,
        kind: SubjectKind,
        keys: Sequence[str],
        window: AggregateWindow,
    ) -> SubjectLookup:
        validate_subject_window(window)
        kept, truncated = bounded_keys(keys)
        eq: tuple[tuple[str, Scalar], ...] = (
            ("domain_id", domain_id),
            ("metric", "subject"),
            ("grain", "hour"),
            ("subject_kind", kind),
        )
        docs: list[AggregateDoc] = []
        for offset in range(0, len(kept), KEYS_PER_QUERY):
            chunk = tuple(kept[offset : offset + KEYS_PER_QUERY])
            docs.extend(await self._docs(customer_id, eq, window, (("series_key", chunk),)))
        return pick_latest(docs, kept, truncated)

    async def newest_subject_points(
        self, customer_id: str, domain_id: str, window: AggregateWindow, limit: int
    ) -> SubjectLookup:
        validate_subject_window(window)
        eq: tuple[tuple[str, Scalar], ...] = (
            ("domain_id", domain_id),
            ("metric", "subject"),
            ("grain", "hour"),
        )
        return pick_newest(await self._docs(customer_id, eq, window), limit)

    async def status(self, customer_id: str) -> AggregateStatus | None:
        doc = await self._rows.get(_partition(customer_id), _STATUS_ID)
        return None if doc is None else AggregateStatus.model_validate(body_of(doc))

    # ---- write side

    async def get_contribution(self, customer_id: str, contribution_id: str) -> Contribution | None:
        doc = await self._rows.get(_partition(customer_id), contribution_id)
        return None if doc is None else Contribution.model_validate(body_of(doc))

    async def put_contribution(self, contribution: Contribution) -> None:
        await self._rows.upsert(
            _partition(contribution.customer_id), contribution.model_dump(mode="json")
        )

    async def delete_contribution(self, customer_id: str, contribution_id: str) -> None:
        try:
            await self._rows.delete(_partition(customer_id), contribution_id)
        except NotFoundError:
            return

    async def list_contributions(
        self, customer_id: str, domain_id: str, day: date
    ) -> list[Contribution]:
        found = pages(
            self._rows,
            _partition(customer_id),
            eq=(("doc_type", "contribution"), ("domain_id", domain_id)),
            compare=(
                ("occurred_at", ">=", f"{day.isoformat()}T00:00:00"),
                ("occurred_at", "<=", f"{day.isoformat()}T23:59:59.999999Z"),
            ),
        )
        rows = [Contribution.model_validate(body_of(doc)) async for doc in found]
        return sorted((c for c in rows if c.occurred.date() == day), key=lambda c: c.id)

    async def replace_bucket(
        self,
        customer_id: str,
        domain_id: str,
        grain: Grain,
        start: str,
        docs: Sequence[AggregateDoc],
    ) -> None:
        bucket = PgQuery(
            limit=MAX_QUERY_LIMIT,
            eq=(
                ("doc_type", "aggregate"),
                ("domain_id", domain_id),
                ("grain", grain),
                ("bucket_start", start),
            ),
        )
        keep = {doc.id for doc in docs}
        async with self._rows.transaction(_partition(customer_id)) as transaction:
            stored = {str(row["id"]): body_of(row) for row in await transaction.query(bucket)}
            for doc in docs:
                body = doc.model_dump(mode="json")
                if stored.get(doc.id) != body:  # a one-event rebuild writes only what changed
                    await transaction.upsert(body)
            for doc_id in sorted(stored.keys() - keep):
                try:
                    await transaction.delete(doc_id)
                except NotFoundError:
                    continue

    async def put_status(self, status: AggregateStatus) -> None:
        await self._rows.upsert(_partition(status.customer_id), status.model_dump(mode="json"))

    async def prune(self, customer_id: str, *, day_cutoff: date, hour_cutoff: datetime) -> int:
        day_limit, hour_limit = day_cutoff.isoformat(), format_bucket(hour_cutoff)
        stale: list[str] = []
        found = pages(
            self._rows,
            _partition(customer_id),
            any_of=(("doc_type", ("aggregate", "contribution")),),
        )
        async for row in found:
            if row["doc_type"] == "contribution":
                is_stale = str(row["occurred_at"])[:10] < day_limit
            elif row["grain"] == "day":
                is_stale = str(row["bucket_start"])[:10] < day_limit
            else:
                is_stale = str(row["bucket_start"]) < hour_limit
            if is_stale:
                stale.append(str(row["id"]))
        for doc_id in stale:
            try:
                await self._rows.delete(_partition(customer_id), doc_id)
            except NotFoundError:
                continue
        return len(stale)
