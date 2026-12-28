"""``LedgerStore`` on the ``cost_ledger`` table (partition ``customer_id``).

Entries (``doc_type`` ``entry``) and allocation records (``allocation``) share the table, with
deterministic ids, as in ``CosmosLedgerStore``. Timestamps are the fixed-width strings of
``format_time``, so the half-open window compares them as text.
"""

from __future__ import annotations

from typing import Final

from neurosphere_core.errors import NotFoundError, StaleVersionError
from neurosphere_core.ledger.models import AllocationRecord, LedgerEntry, format_time
from neurosphere_core.ledger.store import VersionedEntry
from neurosphere_core.ledger.totals import TimeWindow
from neurosphere_core.platform.errors import AlreadyExistsError

from neurosphere_adapters_postgres.collection import ETAG_FIELD, Partition, PgCollection
from neurosphere_adapters_postgres.dataplane.common import body_of, pages
from neurosphere_adapters_postgres.pool import PgDatabase

__all__ = ["LEDGER_CONTAINER", "PgLedgerStore"]

LEDGER_CONTAINER: Final = "cost-ledger"
_FIELDS: Final = ("id", "doc_type", "occurred_at")


def _partition(customer_id: str) -> Partition:
    return {"customer_id": customer_id}


class PgLedgerStore:
    def __init__(self, db: PgDatabase) -> None:
        self._rows = PgCollection(db, LEDGER_CONTAINER, fields=_FIELDS)

    async def read_entry(self, customer_id: str, entry_id: str) -> VersionedEntry | None:
        doc = await self._rows.get(_partition(customer_id), entry_id)
        if doc is None or doc.get("doc_type") != "entry":
            return None
        return VersionedEntry(LedgerEntry.model_validate(body_of(doc)), doc[ETAG_FIELD])

    async def write_entry(self, entry: LedgerEntry, expected_version: str | None) -> bool:
        body = entry.model_dump(mode="json")
        partition = _partition(entry.customer_id)
        try:
            if expected_version is None:
                await self._rows.insert(partition, body)
            else:
                await self._rows.replace(partition, body, if_match=expected_version)
        except (StaleVersionError, NotFoundError):  # a conflict is a StaleVersionError too
            return False
        return True

    async def list_entries(self, customer_id: str, window: TimeWindow) -> list[LedgerEntry]:
        found = pages(
            self._rows,
            _partition(customer_id),
            eq=(("doc_type", "entry"),),
            compare=(
                ("occurred_at", ">=", format_time(window.start)),
                ("occurred_at", "<", format_time(window.end)),
            ),
        )
        return [LedgerEntry.model_validate(body_of(doc)) async for doc in found]

    async def put_allocation(self, record: AllocationRecord) -> None:
        try:
            await self._rows.insert(_partition(record.customer_id), record.model_dump(mode="json"))
        except AlreadyExistsError:
            return  # same observation, same id: already stored

    async def list_allocations(self, customer_id: str) -> list[AllocationRecord]:
        found = pages(self._rows, _partition(customer_id), eq=(("doc_type", "allocation"),))
        return [AllocationRecord.model_validate(body_of(doc)) async for doc in found]
