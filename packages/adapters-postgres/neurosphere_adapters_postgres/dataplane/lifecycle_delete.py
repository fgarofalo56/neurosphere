"""Lifecycle ``DocumentBackend`` over the ledger and catalog tables.

The twins of ``LedgerLifecycleBackend`` and ``CatalogLifecycleBackend``: same record mapping and
export keys (taken from those modules), keyset paging by id, idempotent removal. Each is bound to
one customer (the catalog one also to one cloud) and names no audit table.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Final

from neurosphere_core.catalog import lifecycle_delete as catalog_rules
from neurosphere_core.errors import CapabilityUnavailableError, NotFoundError
from neurosphere_core.ledger import lifecycle_delete as ledger_rules

from neurosphere_adapters_postgres.collection import Partition, PgCollection, PgQuery
from neurosphere_adapters_postgres.pool import PgDatabase

__all__ = ["PgCatalogLifecycleBackend", "PgLedgerLifecycleBackend"]

_MAPPED_LEDGER: Final = ledger_rules.LedgerLifecycleBackend._mapping  # pyright: ignore[reportPrivateUsage]
_MAPPED_CATALOG: Final = catalog_rules.CatalogLifecycleBackend._mapping  # pyright: ignore[reportPrivateUsage]
_LEDGER_EXPORT: Final = ledger_rules._EXPORT_KEYS  # pyright: ignore[reportPrivateUsage]
_CATALOG_EXPORT: Final = catalog_rules._EXPORT_KEYS  # pyright: ignore[reportPrivateUsage]
_CATALOG_TYPES: Final = catalog_rules._DOC_TYPES  # pyright: ignore[reportPrivateUsage]


class PgLedgerLifecycleBackend:
    """Only per-request entries are lifecycle records; allocation records are never touched."""

    def __init__(self, db: PgDatabase, *, customer_id: str) -> None:
        self._rows = PgCollection(db, "cost-ledger", fields=("id", "doc_type"))
        self._partition: Partition = {"customer_id": customer_id}

    async def _entry(self, record_id: str) -> dict[str, Any] | None:
        doc = await self._rows.get(self._partition, record_id)
        return doc if doc is not None and doc.get("doc_type") == "entry" else None

    async def read(self, record_id: str) -> Mapping[str, Any] | None:
        doc = await self._entry(record_id)
        return None if doc is None else _MAPPED_LEDGER(doc)

    async def remove(self, record_id: str) -> None:
        if await self._entry(record_id) is None:
            return  # absent, or not an entry
        try:
            await self._rows.delete(self._partition, record_id)
        except NotFoundError:
            return

    async def page(self, data_class: str, limit: int, after: str | None) -> list[Mapping[str, Any]]:
        if data_class != ledger_rules.DATA_CLASS_ENTRY:
            return []
        query = PgQuery(limit=max(1, limit), eq=(("doc_type", "entry"),), order="id", after=after)
        return [_MAPPED_LEDGER(row) for row in await self._rows.query(self._partition, query)]

    async def page_by_subject(
        self, subject_id: str, limit: int, after: str | None
    ) -> list[Mapping[str, Any]]:
        return []  # ledger entries carry no person identifier

    async def redact_subject(self, record_id: str) -> None:
        raise CapabilityUnavailableError("pseudonymize_unsupported")

    async def project(self, record_id: str) -> Mapping[str, Any]:
        doc = await self._entry(record_id)
        if doc is None:
            return {}
        return {key: doc[key] for key in _LEDGER_EXPORT if key in doc}


class PgCatalogLifecycleBackend:
    """Whole catalog documents by storage id. Every read binds this cloud and customer."""

    def __init__(self, db: PgDatabase, *, cloud: str, customer_id: str) -> None:
        self._rows = PgCollection(
            db, "catalog", fields=("id", "doc_type"), allow_cross_partition=True
        )
        self._cloud = cloud
        self._customer = customer_id

    async def _search(self, query: PgQuery) -> list[dict[str, Any]]:
        return await self._rows.query_across_partitions(
            cloud=self._cloud, customer_id=self._customer, query=query
        )

    async def _find(self, record_id: str) -> dict[str, Any] | None:
        rows = await self._search(PgQuery(limit=1, eq=(("id", record_id),)))
        return rows[0] if rows else None

    async def read(self, record_id: str) -> Mapping[str, Any] | None:
        doc = await self._find(record_id)
        return None if doc is None else _MAPPED_CATALOG(doc)

    async def remove(self, record_id: str) -> None:
        doc = await self._find(record_id)
        if doc is None:
            return
        try:
            await self._rows.delete({"domain": str(doc["domain"])}, record_id)
        except NotFoundError:
            return

    async def page(self, data_class: str, limit: int, after: str | None) -> list[Mapping[str, Any]]:
        prefix = catalog_rules.DATA_CLASS_PREFIX
        if not data_class.startswith(prefix):
            return []
        doc_type = data_class[len(prefix) :]
        if doc_type not in _CATALOG_TYPES:
            return []
        query = PgQuery(limit=max(1, limit), eq=(("doc_type", doc_type),), order="id", after=after)
        return [_MAPPED_CATALOG(row) for row in await self._search(query)]

    async def page_by_subject(
        self, subject_id: str, limit: int, after: str | None
    ) -> list[Mapping[str, Any]]:
        return []  # catalog documents are not keyed by a data subject

    async def redact_subject(self, record_id: str) -> None:
        raise CapabilityUnavailableError("pseudonymize_unsupported")

    async def project(self, record_id: str) -> Mapping[str, Any]:
        doc = await self._find(record_id)
        if doc is None:
            return {}
        return {key: doc[key] for key in _CATALOG_EXPORT if key in doc}
