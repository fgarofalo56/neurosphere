"""The worker ports whose stores live in this package (see the package docstring).

``neurosphere_adapters_postgres.registry.dataplane`` registers them and loads this module by name,
in a worker process only. Each factory gets ``(ctx, backends)``; options are strict.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import replace

from neurosphere_adapters_postgres.foundation.review_queue import PostgresReviewQueue
from neurosphere_adapters_postgres.registry.composition import (
    PgDocuments,
    database_of,
    options_of,
    require_container,
    shared_database,
)
from neurosphere_core.clients.lifetime import ClientLifetime
from neurosphere_core.platform.registry import BackendContext, Backends, PortName
from neurosphere_core.pricing.models import PriceSnapshot

from neurosphere_workers.archive.factory import require_sink_cloud
from neurosphere_workers.archive.settings import resolve_pseudonym_key
from neurosphere_workers.archive.sink import BlobArchiveSink
from neurosphere_workers.postgres_stores.checkpoint import PgRuntimeCheckpointStore
from neurosphere_workers.postgres_stores.ingestion import PgAcceptedMarkerStore, PgWatermarkStore
from neurosphere_workers.postgres_stores.outbox import PgCheckpointStore, PgOutboxStore
from neurosphere_workers.postgres_stores.quarantine import PgCandidateQuarantine
from neurosphere_workers.projections.outbox import OutboxReader
from neurosphere_workers.runtime.backends import IngestionStores

__all__ = [
    "ingestion_stores",
    "outbox_reader",
    "price_snapshot_loader",
    "projection_stores",
    "runtime_checkpoints",
]


def _handle(value: object) -> PgDocuments:
    if not isinstance(value, PgDocuments):
        raise TypeError("option 'db' was not built by the PostgreSQL backend")
    return value


def runtime_checkpoints(ctx: BackendContext, backends: Backends) -> object:
    options = options_of(ctx, ("customer_id",), "worker_runtime_checkpoints")
    return PgRuntimeCheckpointStore(database_of(ctx, backends), customer_id=options["customer_id"])


def outbox_reader(ctx: BackendContext, backends: Backends) -> object:
    db = _handle(options_of(ctx, ("db",), "worker_outbox_reader")["db"]).db
    return OutboxReader(PgOutboxStore(db), PgCheckpointStore(db))


def projection_stores(ctx: BackendContext, backends: Backends) -> object:
    options_of(ctx, (), "worker_projection_stores")
    db = database_of(ctx, backends)
    return PostgresReviewQueue(db), PgCandidateQuarantine(db)


def price_snapshot_loader(
    ctx: BackendContext, backends: Backends
) -> Callable[[], Awaitable[list[PriceSnapshot]]]:
    """Every stored snapshot. The caller gives no lifetime, so each load owns its own pool."""
    # ``cosmos_account`` and ``local_endpoint`` name a Cosmos account: nothing to do here.
    options_of(ctx, ("cosmos_account", "local_endpoint"), "worker_price_snapshot_loader")

    async def load() -> list[PriceSnapshot]:
        from neurosphere_adapters_postgres.dataplane.prices import PgPriceSnapshotRows

        async with ClientLifetime() as lifetime:
            db = shared_database(replace(ctx, lifetime=lifetime), backends)
            return await PgPriceSnapshotRows(db).list()

    return load


async def ingestion_stores(ctx: BackendContext, backends: Backends) -> IngestionStores:
    """Every sink and store ``build_pipeline_deps`` composes. Nothing is created here: the
    operator applies the schema and provisions the buckets."""
    options = options_of(
        ctx,
        ("ingestion", "ledger", "archive", "quarantine", "constructors"),
        "worker_ingestion_stores",
    )
    ingestion, ledger = options["ingestion"], options["ledger"]
    archive = options["archive"]  # the quarantine bucket is named by the adapter's settings
    for names, key, own in (
        (ingestion, "markers_container", "ingestion-accepted"),
        (ingestion, "watermarks_container", "ingestion-watermarks"),
        (ledger, "ledger_container", "cost-ledger"),
        (ledger, "outbox_container", "outbox"),
        (ledger, "checkpoint_container", "outbox-checkpoints"),
    ):
        require_container({key: getattr(names, key)}, key, own)
    db = database_of(ctx, backends)

    def objects(purpose: str) -> object:
        # The adapter probes atomic create for these two purposes and refuses a store without it.
        changes = {"options": {"purpose": purpose}, "documents": None}
        return backends.create(PortName.object_store, replace(ctx, **changes))

    from neurosphere_adapters_postgres.dataplane.ledger import PgLedgerStore

    return IngestionStores(
        markers=PgAcceptedMarkerStore(db),
        watermarks=PgWatermarkStore(db),
        ledger_store=PgLedgerStore(db),
        outbox_store=PgOutboxStore(db),
        archive=BlobArchiveSink(
            objects("archive"),  # type: ignore[arg-type]
            cloud=require_sink_cloud(ctx.settings),
            pseudonym_key=resolve_pseudonym_key(archive, env=ctx.settings.env),
        ),
        quarantine=options["constructors"].quarantine_sink(objects("quarantine")),
    )
