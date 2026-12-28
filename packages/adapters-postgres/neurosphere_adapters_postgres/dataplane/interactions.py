"""The interaction index (``IndexBackend``) on ``interaction_index``.

Partition ``customer_id``, ``domain_id``. Documents are exactly the ones Cosmos holds
(``index_document``: metadata only, no content property). Content stays in the encrypted blob
store and never reaches this table.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any, Final

from neurosphere_contracts.interactions.v1.interaction_record import InteractionRecord
from neurosphere_core.errors import (
    DependencyTransientError,
    ForbiddenError,
    InternalError,
    NotFoundError,
)
from neurosphere_core.interactions.models import (
    INTERACTION_EXISTS,
    INTERACTION_NOT_FOUND,
    INTERACTION_STORE_UNAVAILABLE,
    INVALID_QUERY,
    MAX_QUERY_PAGE_SIZE,
    IndexPage,
    InteractionQuery,
    InteractionStoreError,
    decode_continuation,
    encode_continuation,
    format_timestamp,
    index_document,
    record_from_document,
)
from neurosphere_core.platform.errors import AlreadyExistsError

from neurosphere_adapters_postgres.collection import Partition, PgCollection, PgQuery
from neurosphere_adapters_postgres.dataplane.common import body_of
from neurosphere_adapters_postgres.pool import PgDatabase

__all__ = ["PgInteractionIndex"]

INDEX_CONTAINER: Final = "interaction_index"
_FIELDS: Final = (
    "id",
    "interaction_id",
    "captured_at",
    "agent_id",
    "principal_id",
    "tool_id",
    "data_asset_ids",
    "sensitivity_categories",
    "findings_summary",
)


def _partition(customer_id: str, domain_id: str) -> Partition:
    return {"customer_id": customer_id, "domain_id": domain_id}


@contextmanager
def _unavailable() -> Iterator[None]:
    """Database failures as the store's ``InteractionStoreError``, as Cosmos ones arrive."""
    try:
        yield
    except (DependencyTransientError, ForbiddenError, InternalError):
        raise InteractionStoreError(INTERACTION_STORE_UNAVAILABLE) from None


class PgInteractionIndex:
    def __init__(self, db: PgDatabase) -> None:
        self._rows = PgCollection(db, INDEX_CONTAINER, fields=_FIELDS, allow_cross_partition=True)

    async def get(
        self, customer_id: str, domain_id: str, interaction_id: str
    ) -> InteractionRecord | None:
        with _unavailable():
            row = await self._rows.get(_partition(customer_id, domain_id), interaction_id)
        return None if row is None else record_from_document(body_of(row))

    async def create(self, record: InteractionRecord) -> None:
        doc = index_document(record)
        try:
            with _unavailable():
                await self._rows.insert(_partition(doc["customer_id"], doc["domain_id"]), doc)
        except AlreadyExistsError:
            raise InteractionStoreError(INTERACTION_EXISTS) from None

    async def replace(self, record: InteractionRecord) -> None:
        doc = index_document(record)
        partition = _partition(doc["customer_id"], doc["domain_id"])
        with _unavailable():
            async with self._rows.transaction(partition) as transaction:
                if await transaction.get_for_update(doc["id"]) is None:
                    raise InteractionStoreError(INTERACTION_NOT_FOUND)
                await transaction.upsert(doc)

    async def delete(self, customer_id: str, domain_id: str, interaction_id: str) -> bool:
        with _unavailable():
            try:
                await self._rows.delete(_partition(customer_id, domain_id), interaction_id)
            except NotFoundError:
                return False
        return True

    async def query(self, query: InteractionQuery) -> IndexPage:
        position = decode_continuation(query)
        after: tuple[str, str] | None = None
        if position is not None:
            if not (
                isinstance(position, list)
                and len(position) == 2
                and all(isinstance(part, str) for part in position)
            ):
                raise InteractionStoreError(INVALID_QUERY)
            after = (position[0], position[1])
        eq = tuple(
            (field, value)
            for field, value in (
                ("agent_id", query.agent_id),
                ("principal_id", query.principal_id),
                ("tool_id", query.tool_id),
            )
            if value is not None
        )
        contains: list[tuple[str, Any]] = []
        if query.data_asset_id is not None:
            contains.append(("data_asset_ids", [query.data_asset_id]))
        if query.sensitivity_category is not None:
            contains.append(("sensitivity_categories", [query.sensitivity_category]))
        if query.detected_category is not None:
            contains.append(("findings_summary", [{"category": query.detected_category}]))
        compare: list[tuple[str, Any, str]] = []
        if query.captured_from is not None:
            compare.append(("captured_at", ">=", format_timestamp(query.captured_from)))
        if query.captured_before is not None:
            compare.append(("captured_at", "<", format_timestamp(query.captured_before)))
        read = PgQuery(
            limit=query.page_size + 1,
            eq=eq,
            contains=tuple(contains),
            compare=tuple(compare),
            order="captured_at",
            descending=True,
            after_key=after,
        )
        with _unavailable():
            rows = await self._rows.query(_partition(query.customer_id, query.domain_id), read)
        page = rows[: query.page_size]
        token = (
            encode_continuation(query, [str(page[-1]["captured_at"]), str(page[-1]["id"])])
            if len(rows) > query.page_size
            else None
        )
        items = tuple(record_from_document(body_of(row)) for row in page)
        return IndexPage(items=items, continuation=token)

    async def list_records(
        self,
        *,
        limit: int,
        after: str | None = None,
        customer_id: str | None = None,
        principal_id: str | None = None,
    ) -> list[InteractionRecord]:
        """By ``interaction_id``. ``customer_id=None`` reads every customer, as the Protocol
        allows the lifecycle engine to; every other caller names one."""
        if not 1 <= limit <= MAX_QUERY_PAGE_SIZE:
            raise InteractionStoreError(INVALID_QUERY)
        read = PgQuery(
            limit=limit,
            eq=() if principal_id is None else (("principal_id", principal_id),),
            order="id",
            after=after,
        )
        with _unavailable():
            if customer_id is None:
                rows = await self._rows.query_everything(read)
            else:
                rows = await self._rows.query_customer(customer_id, read)
        return [record_from_document(body_of(row)) for row in rows]
