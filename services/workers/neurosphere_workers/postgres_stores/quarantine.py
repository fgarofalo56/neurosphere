"""The catalog ``CandidateQuarantine`` on PostgreSQL (``catalog_quarantine``).

Upsert by candidate edge id, so a replay leaves one record. Any store failure fails the outbox
entry with the same reason code as the Cosmos sink.
"""

from __future__ import annotations

from neurosphere_adapters_postgres.collection import PgCollection
from neurosphere_adapters_postgres.pool import PgDatabase
from neurosphere_core.errors import DependencyTransientError

from neurosphere_workers.projections.catalog.quarantine import CandidateQuarantineRecord

__all__ = ["PgCandidateQuarantine"]


class PgCandidateQuarantine:
    def __init__(self, db: PgDatabase) -> None:
        self._rows = PgCollection(db, "catalog_quarantine")

    async def write(self, record: CandidateQuarantineRecord) -> None:
        partition = {"customer_id": record.customer_id, "domain_id": record.domain_id}
        try:
            await self._rows.upsert(partition, record.model_dump(mode="json"))
        except Exception as exc:
            raise DependencyTransientError(
                "candidate quarantine unavailable", reason="candidate_quarantine_unavailable"
            ) from exc
