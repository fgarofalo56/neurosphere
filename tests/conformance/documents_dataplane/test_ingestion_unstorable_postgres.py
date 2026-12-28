"""The ingestion pipeline over the PostgreSQL ledger and markers: an event holding U+0000, which
``jsonb`` refuses, must not stop its partition."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from dp_support import HERE, load
from neurosphere_adapters_postgres.dataplane.ledger import PgLedgerStore
from neurosphere_adapters_postgres.pool import PgDatabase
from neurosphere_core.ledger import CostLedger, PriceTable
from neurosphere_workers.ingestion.fakes import FakeArchiveSink, FakeQuarantineSink
from neurosphere_workers.ingestion.pipeline import PipelineDeps, process_batch
from neurosphere_workers.ingestion.reasons import QuarantineReason
from neurosphere_workers.postgres_stores.ingestion import (
    PgAcceptedMarkerStore,
    PgWatermarkStore,
)
from neurosphere_workers.postgres_stores.outbox import PgOutboxStore
from neurosphere_workers.projections.outbox import CostLedgerSink, OutboxWriter

pytestmark = pytest.mark.portable

support: Any = load(
    "dp_ingestion_support",
    HERE.parents[2] / "services" / "workers" / "tests" / "ingestion" / "support.py",
)


async def test_nul_events_are_quarantined_and_the_next_event_is_accepted(
    pg_database: PgDatabase,
) -> None:
    customer = f"cust-{uuid.uuid4().hex[:10]}"
    template = support.rich_telemetry()
    template.update(customer_id=customer, span_kind="model_call", request_id="req-1")

    def event(event_id: str, **fields: Any) -> dict[str, Any]:
        doc = support.telemetry_at(template, event_id, support.T0)
        doc.update(request_id=f"req-{event_id}", **fields)
        return doc

    batch = [
        support.raw_event(event("evt-model", model="a\x00b"), 0),
        support.raw_event(event("evt\x00id"), 1),
        support.raw_event(event("evt-good"), 2),
    ]
    quarantine = FakeQuarantineSink()
    outbox = PgOutboxStore(pg_database, settle_seconds=0)
    deps = PipelineDeps(
        quarantine=quarantine,
        archive=FakeArchiveSink(),
        ledger=CostLedgerSink(
            CostLedger(PgLedgerStore(pg_database)), OutboxWriter(outbox), PriceTable([])
        ),
        markers=PgAcceptedMarkerStore(pg_database),
        watermarks=PgWatermarkStore(pg_database),
        cloud=template["cloud"],
    )

    result = await process_batch(batch, deps, support.settings())

    assert result.quarantined == {QuarantineReason.INVALID_SCHEMA: 2}
    assert (result.accepted, result.checkpoint) == (1, "0:2")
    stored = await outbox.read_after(customer, None, 10)
    assert stored
    assert all("evt-model" not in s.entry.id for s in stored)
