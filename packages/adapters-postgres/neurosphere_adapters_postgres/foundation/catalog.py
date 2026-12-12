"""The catalog on PostgreSQL: a ``DocBackend`` over the ``catalog`` table (PRP-89 item 2).

``CatalogEngine`` holds every catalog rule; this module only stores and finds documents, with the
semantics of ``CosmosBackend`` (``catalog/repo/cosmos.py``).

Partition. The table is partitioned on ``domain`` alone (``/domain``, the flat shape). Both
``PartitionKeyShape`` values write a ``domain`` field equal to ``domain_id``: the flat shape holds
only that field; the hierarchical ``/tenant, /domain, /shard`` shape adds ``tenant`` (the customer)
and ``shard`` as ordinary document fields, which no statement here needs. A write is refused when
``domain`` differs from ``domain_id`` or ``tenant`` from ``customer_id``, so the partition column
and the scope fields never disagree.

Isolation. The partition column is shared by every customer that uses the same domain value, so it
is not a tenant boundary. Every query therefore also binds ``doc_type``, ``cloud`` and
``customer_id``, and, when ``scope.domains`` is not ``None``, ``domain_id`` membership. An empty
domain tuple returns nothing without SQL. ``domains=None`` (the engine's internal uniqueness
checks) is the one query without partition values: it goes through ``query_across_partitions``,
which refuses to build unless ``cloud`` and ``customer_id`` are bound. A replace locks the stored
row and refuses one that belongs to another customer, cloud or document type.

Paging. The engine orders by ``ref`` (unique per document type and customer: the canonical id
carries both) or by ``sort_key`` (timestamp plus id), and continues strictly after the last value,
so no row is lost. The ``id`` tie-break of the statement only makes equal values deterministic.

Errors. Insert on an existing id raises ``DocConflictError``; replace of a stale or missing
document raises ``DocPreconditionFailedError``, as Cosmos does. Store outages arrive from the
collection helper as ``DependencyTransientError``.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Final

from neurosphere_core.catalog.partitioning import DEFAULT_SHARD_COUNT, PartitionKeyShape
from neurosphere_core.catalog.repo.backend import (
    FIELDS,
    DocConflictError,
    DocPreconditionFailedError,
    Query,
)
from neurosphere_core.catalog.repo.engine import CatalogEngine
from neurosphere_core.errors import InvalidSchemaError, NotFoundError, StaleVersionError
from neurosphere_core.platform.errors import AlreadyExistsError

from neurosphere_adapters_postgres.collection import MAX_PARTITIONS, PgCollection, PgQuery
from neurosphere_adapters_postgres.pool import PgDatabase

__all__ = ["PostgresCatalogRepository", "PostgresDocBackend"]

_REASON: Final = "postgres_catalog_document_invalid"
#: Fields every query may name: the engine's allowlist plus the scope fields the backend binds.
_QUERY_FIELDS: Final = FIELDS | {"doc_type", "cloud", "customer_id", "domain_id"}
#: Document fields that identify the owner of a stored row.
_OWNER: Final = ("doc_type", "cloud", "customer_id", "domain_id")


def _partition(doc: dict[str, Any]) -> dict[str, str]:
    """The partition of ``doc``, after checking the fields that tie it to its scope."""
    domain = doc.get("domain")
    if not isinstance(domain, str) or not domain or doc.get("domain_id") != domain:
        raise InvalidSchemaError("the document's domain must equal its domain_id", reason=_REASON)
    if "tenant" in doc and doc["tenant"] != doc.get("customer_id"):
        raise InvalidSchemaError("the document's tenant must equal its customer_id", reason=_REASON)
    if not isinstance(doc.get("id"), str):
        raise InvalidSchemaError("the document has no id", reason=_REASON)
    return {"domain": domain}


class PostgresDocBackend:
    """``DocBackend`` over the ``catalog`` table."""

    def __init__(self, db: PgDatabase) -> None:
        self._docs = PgCollection(db, "catalog", fields=_QUERY_FIELDS, allow_cross_partition=True)

    async def query(self, query: Query) -> Sequence[dict[str, Any]]:
        scope = query.scope
        domains = None if scope.domains is None else tuple(dict.fromkeys(scope.domains))
        if domains is not None and not domains:
            return []  # an empty scope is an empty answer; no statement runs
        any_of: list[tuple[str, tuple[str | int | bool, ...]]] = list(query.any_of)
        if domains is not None:
            any_of.insert(0, ("domain_id", domains))
        pg_query = PgQuery(
            limit=query.limit,
            eq=(
                ("doc_type", query.doc_type),
                ("cloud", scope.cloud),
                ("customer_id", scope.customer_id),
                *query.eq,
            ),
            any_of=tuple(any_of),
            either=query.either,
            order=query.order,
            descending=query.descending,
            after=query.after,
        )
        if domains is not None and len(domains) <= MAX_PARTITIONS:
            return await self._docs.query_partitions([{"domain": d} for d in domains], pg_query)
        return await self._docs.query_across_partitions(
            cloud=scope.cloud, customer_id=scope.customer_id, query=pg_query
        )

    async def insert(self, doc: dict[str, Any]) -> dict[str, Any]:
        partition = _partition(doc)
        try:
            return await self._docs.insert(partition, doc)
        except AlreadyExistsError:
            raise DocConflictError from None

    async def replace(self, doc: dict[str, Any], if_match: str) -> dict[str, Any]:
        partition = _partition(doc)
        try:
            async with self._docs.transaction(partition) as transaction:
                current = await transaction.get_for_update(doc["id"])
                if current is None or any(current.get(f) != doc.get(f) for f in _OWNER):
                    raise DocPreconditionFailedError
                return await transaction.replace(doc, if_match=if_match)
        except (NotFoundError, StaleVersionError):
            raise DocPreconditionFailedError from None


class PostgresCatalogRepository(CatalogEngine):
    """``CatalogRepository`` on PostgreSQL, for the document ``shape`` the engine writes."""

    def __init__(
        self,
        db: PgDatabase,
        shape: PartitionKeyShape = PartitionKeyShape.FLAT_DOMAIN,
        *,
        shard_count: int = DEFAULT_SHARD_COUNT,
    ) -> None:
        super().__init__(PostgresDocBackend(db), shape, shard_count=shard_count)
