"""PostgreSQL catalog review queue (PRP-89 item 5).

Table ``catalog_review_queue``, partition columns ``customer_id`` and ``domain_id`` (the same
container as the Cosmos queue). Each document is :class:`ReviewItem` plus ``sort_key``
(``<created_at>|<id>``), so the observable behaviour matches
``neurosphere_core.catalog.review_queue_cosmos.CosmosReviewQueue``: ``enqueue`` is idempotent by
item id, at most one open item exists per edge, reason and governing decision, ``list_open`` is
oldest first and bounded, and an item outside the scope is indistinguishable from a missing one.

Open-conflict marker. A deterministic marker document (id derived from edge, reason and governing
decision, same partition as the item) is written in the same transaction as the item. Two
concurrent enqueues of one conflict collide on the marker's primary key, so exactly one commits.
Unlike Cosmos, which writes the two documents one after the other and must take over a marker
whose item never landed (a stale-marker takeover), PostgreSQL commits both or neither, so a marker
without its item cannot exist and no takeover is needed. ``resolve`` deletes the marker in the
transaction that marks the item resolved, so a later conflict can be enqueued again. Markers carry
``kind = "open_marker"`` and ``status = "marker"`` and have no ``sort_key``: no read returns one.

Every query binds the cloud, the customer and the domains of the caller's scope in addition to the
partition columns.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Mapping
from contextlib import suppress
from datetime import UTC, datetime
from typing import Any, Final

from neurosphere_core.catalog.review_queue import ReviewItem, ReviewResolution
from neurosphere_core.catalog.rules import format_timestamp
from neurosphere_core.errors import DependencyTransientError, ForbiddenError, NotFoundError
from neurosphere_core.platform.errors import AlreadyExistsError
from neurosphere_core.scope import IdentityScope
from pydantic import ValidationError

from neurosphere_adapters_postgres.collection import Document, PgCollection, PgQuery
from neurosphere_adapters_postgres.pool import PgDatabase

__all__ = [
    "MARKER_KIND",
    "REVIEW_QUEUE_CONTAINER",
    "REVIEW_QUEUE_FIELDS",
    "PostgresReviewQueue",
]

REVIEW_QUEUE_CONTAINER: Final = "catalog_review_queue"
REVIEW_QUEUE_FIELDS: Final = (
    "id",
    "kind",
    "status",
    "sort_key",
    "cloud",
    "customer_id",
    "domain_id",
)
#: Equal to ``review_queue_cosmos.MARKER_KIND``; a test pins it (the Azure module is not imported).
MARKER_KIND: Final = "open_marker"
_QUERY_FIELDS: Final = frozenset({"sort_key"})


def _visible(scope: IdentityScope, item: ReviewItem) -> bool:
    return (
        item.cloud == scope.cloud
        and item.customer_id == scope.customer_id
        and item.domain_id in scope.allowed_domains
    )


def _body(item: ReviewItem) -> dict[str, Any]:
    body = item.model_dump(mode="json")
    body["sort_key"] = f"{item.created_at}|{item.id}"
    return body


def _marker_id(item: ReviewItem) -> str:
    key = "|".join((item.edge_id, item.reason, item.governing_override_id or ""))
    return "open-" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:48]


def _marker_body(item: ReviewItem, now: datetime) -> dict[str, Any]:
    """Deterministic open-conflict marker: same partition as the item, never listed."""
    return {
        "id": _marker_id(item),
        "kind": MARKER_KIND,
        "status": "marker",  # never matches the open-item queries
        "item_id": item.id,
        "edge_id": item.edge_id,
        "cloud": item.cloud,
        "customer_id": item.customer_id,
        "domain_id": item.domain_id,
        "created_at": format_timestamp(now),
    }


def _partition(customer_id: str, domain_id: str) -> dict[str, str]:
    return {"customer_id": customer_id, "domain_id": domain_id}


def _from_row(row: Mapping[str, Any]) -> ReviewItem:
    document = {k: v for k, v in row.items() if not k.startswith("_") and k not in _QUERY_FIELDS}
    try:
        return ReviewItem.model_validate(document)
    except ValidationError as exc:
        raise DependencyTransientError(
            "stored review item failed validation",
            reason="review_queue_record_invalid",
            upstream_invalid=True,
        ) from exc


class PostgresReviewQueue:
    """:class:`neurosphere_core.catalog.review_queue.ReviewQueue` on one PostgreSQL table."""

    def __init__(
        self,
        db: PgDatabase,
        *,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._rows = PgCollection(db, REVIEW_QUEUE_CONTAINER, fields=REVIEW_QUEUE_FIELDS)
        self._now = now

    def _partitions(self, scope: IdentityScope) -> list[dict[str, str]]:
        return [_partition(scope.customer_id, domain) for domain in scope.allowed_domains]

    def _scope_query(
        self,
        scope: IdentityScope,
        *,
        limit: int,
        eq: tuple[tuple[str, str], ...] = (),
        order: str | None = None,
    ) -> PgQuery:
        """``eq`` plus the scope's cloud, customer and domains (on top of the partitions)."""
        return PgQuery(
            limit=limit,
            eq=(*eq, ("cloud", scope.cloud), ("customer_id", scope.customer_id)),
            any_of=(("domain_id", tuple(scope.allowed_domains)),),
            order=order,
        )

    async def enqueue(self, scope: IdentityScope, item: ReviewItem) -> bool:
        if not _visible(scope, item):
            raise ForbiddenError("review item is outside the caller's scope")
        partition = _partition(item.customer_id, item.domain_id)
        try:
            async with self._rows.transaction(partition) as tx:
                # Both inserts or neither. The marker serialises concurrent enqueues of one
                # conflict; a conflict on either insert leaves the block, which rolls back.
                await tx.insert(_marker_body(item, self._now()))
                await tx.insert(_body(item))
        except AlreadyExistsError:  # a subclass of StaleVersionError: nothing else is caught here
            return False
        return True

    async def get(self, scope: IdentityScope, item_id: str) -> ReviewItem | None:
        found = await self._find(scope, item_id)
        return None if found is None else _from_row(found)

    async def list_open(self, scope: IdentityScope, limit: int = 100) -> tuple[ReviewItem, ...]:
        bounded = max(1, min(limit, 500))
        if not scope.allowed_domains:
            return ()
        query = self._scope_query(scope, limit=bounded, eq=(("status", "open"),), order="sort_key")
        rows = await self._rows.query_partitions(self._partitions(scope), query)
        return tuple(_from_row(row) for row in rows if row.get("kind") != MARKER_KIND)

    async def resolve(
        self,
        scope: IdentityScope,
        item_id: str,
        *,
        resolved_by: str,
        resolution: ReviewResolution,
        resolved_at: str,
    ) -> ReviewItem:
        found = await self._find(scope, item_id)
        if found is None:
            raise ForbiddenError("review item not found in the caller's scope")
        partition = _partition(str(found["customer_id"]), str(found["domain_id"]))
        async with self._rows.transaction(partition) as tx:
            row = await tx.get_for_update(item_id)  # serialises concurrent stewards
            if row is None or row.get("kind") == MARKER_KIND or row.get("cloud") != scope.cloud:
                raise ForbiddenError("review item not found in the caller's scope")
            updated = _from_row(row).model_copy(
                update={
                    "status": "resolved",
                    "resolved_by": resolved_by,
                    "resolution": resolution,
                    "resolved_at": resolved_at,
                }
            )
            stored = await tx.replace(_body(updated), if_match=str(row["_etag"]))
            result = _from_row(stored)
            with suppress(NotFoundError):  # gone already (an earlier resolve); tx stays usable
                await tx.delete(_marker_id(result))
        return result

    async def _find(self, scope: IdentityScope, item_id: str) -> Document | None:
        """The stored item in scope; markers are never returned."""
        if not scope.allowed_domains:
            return None
        query = self._scope_query(scope, limit=2, eq=(("id", item_id),))
        rows = await self._rows.query_partitions(self._partitions(scope), query)
        return next((row for row in rows if row.get("kind") != MARKER_KIND), None)
