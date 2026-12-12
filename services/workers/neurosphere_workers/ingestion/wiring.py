"""Production wiring for the normalizer: real sinks and stores built from settings.

``build_pipeline_deps`` is the single construction path used by ``python -m
neurosphere_workers.ingestion`` and by the quarantine replay CLI, so a replay runs through exactly
the sinks the live consumer uses (PRP-07: replay never writes the ledger directly).

Sinks, all behind the item 2 protocols:

* quarantine: ``BlobQuarantineSink`` over the quarantine container,
* archive: ``create_archive_sink`` (one cloud, one storage account),
* ledger: ``CostLedgerSink`` over the Cosmos ledger and outbox containers.

Containers (blob and Cosmos) are created if missing ONLY when ``NS_ENV=local`` (emulators).
Everywhere else they are provisioned by IaC; a missing one is a clear startup error, never a
silent create. Client lifetimes belong to the caller's ``ClientLifetime``.

Prices: ``NS_LEDGER_PRICE_TABLE_FILE`` names an optional JSON file ``{"versions": [...]}`` of
``PriceVersion`` documents. Without it the table is EMPTY, so every estimate is honestly
``price_unresolved``; prices are never invented here.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from neurosphere_core.clients import ClientLifetime, create_cosmos_client
from neurosphere_core.cloud import Settings
from neurosphere_core.errors import InvalidSchemaError, ValidationIssue
from neurosphere_core.ledger import CostLedger, PriceTable, PriceVersion
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from neurosphere_workers.archive.factory import create_archive_sink, require_sink_cloud
from neurosphere_workers.archive.settings import ArchiveSettings
from neurosphere_workers.ingestion.pipeline import PipelineDeps
from neurosphere_workers.ingestion.settings import IngestionSettings
from neurosphere_workers.projections.outbox import CostLedgerSink, OutboxWriter
from neurosphere_workers.quarantine import (
    BlobQuarantineSink,
    QuarantineSettings,
    create_quarantine_container,
)
from neurosphere_workers.runtime.backends import (
    PipelineConstructors,
    WorkerPortName,
    provider_module,
    select_worker_backends,
)


class LedgerSettings(BaseSettings):
    """Ledger/outbox wiring (env prefix ``NS_LEDGER_``). Cosmos database comes from ingestion."""

    model_config = SettingsConfigDict(env_prefix="NS_LEDGER_", frozen=True, extra="forbid")

    ledger_container: str = Field(default="cost-ledger", min_length=1)
    outbox_container: str = Field(default="outbox", min_length=1)
    # Per-sink outbox checkpoints (read side, PRP-10+); created/checked here so IaC drift shows
    # up at startup rather than at the first projection.
    checkpoint_container: str = Field(default="outbox-checkpoints", min_length=1)
    # Optional synthetic/operator price sheet. None -> empty table -> price_unresolved.
    price_table_file: Path | None = None


def _config_error(pointer: str, detail: str) -> InvalidSchemaError:
    return InvalidSchemaError(detail, errors=[ValidationIssue(pointer, detail)], reason="config")


def load_price_table(path: Path | None) -> PriceTable:
    """The configured price sheet, or an EMPTY table (estimates become ``price_unresolved``)."""
    if path is None:
        return PriceTable([])
    doc = json.loads(path.read_text(encoding="utf-8"))
    return PriceTable([PriceVersion.model_validate(v) for v in doc["versions"]])


async def ensure_blob_container(client: Any, name: str, *, create: bool) -> None:
    """Create (local) or verify (everywhere else) one blob container."""
    await provider_module().ensure_blob_container(client, name, create=create)


async def ensure_cosmos_containers(database: Any, names: list[str], *, create: bool) -> None:
    """Create (local) or verify (everywhere else) the Cosmos containers."""
    await provider_module().ensure_cosmos_containers(database, names, create=create)


def _blob_container_client(
    settings: Settings, name: str, account: str | None, lifetime: ClientLifetime
) -> Any:
    """A container client used only for the existence check/creation of name."""
    backends = select_worker_backends(settings)
    return backends.port(
        WorkerPortName.blob_probe, settings, lifetime=lifetime, container=name, account=account
    )


async def build_pipeline_deps(
    settings: Settings,
    *,
    lifetime: ClientLifetime,
    ingestion: IngestionSettings | None = None,
    ledger: LedgerSettings | None = None,
    archive: ArchiveSettings | None = None,
    quarantine: QuarantineSettings | None = None,
    price_table: PriceTable | None = None,
) -> PipelineDeps:
    """Compose every sink and store from the backend ports. Raises a config error for missing
    infrastructure and PortUnavailableError when the platform has no backend registered.

    price_table (PRP-44: stored snapshots merged with the file table) replaces the file table
    NS_LEDGER_PRICE_TABLE_FILE names when given.
    """
    cloud = require_sink_cloud(settings)  # fail closed before any resource is touched
    ingestion = ingestion or IngestionSettings()
    ledger = ledger or LedgerSettings()
    archive = archive or ArchiveSettings()
    quarantine = quarantine or QuarantineSettings()

    backends = select_worker_backends(settings)
    stores = await backends.aport(
        WorkerPortName.ingestion_stores,
        settings,
        lifetime=lifetime,
        ingestion=ingestion,
        ledger=ledger,
        archive=archive,
        quarantine=quarantine,
        constructors=PipelineConstructors(
            create_cosmos_client=create_cosmos_client,
            blob_probe=_blob_container_client,
            create_quarantine_container=create_quarantine_container,
            quarantine_sink=BlobQuarantineSink,
            create_archive_sink=create_archive_sink,
        ),
    )
    ledger_sink = CostLedgerSink(
        CostLedger(stores.ledger_store),
        OutboxWriter(stores.outbox_store),
        price_table if price_table is not None else load_price_table(ledger.price_table_file),
    )
    return PipelineDeps(
        quarantine=stores.quarantine,
        archive=stores.archive,
        ledger=ledger_sink,
        markers=stores.markers,
        watermarks=stores.watermarks,
        cloud=cloud,
    )
