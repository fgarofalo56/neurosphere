"""The ingestion ledger price table from stored price snapshots plus the file table (item 5)."""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING, Any, Final

from neurosphere_core.admin.platform import merge_price_tables
from neurosphere_core.ledger import PriceTable
from neurosphere_core.platform.errors import PortUnavailableError
from neurosphere_core.pricing.models import PriceSnapshot

from neurosphere_workers.ingestion.wiring import LedgerSettings, load_price_table
from neurosphere_workers.runtime.backends import WorkerPortName, select_worker_backends

if TYPE_CHECKING:
    from neurosphere_workers.runtime.factories import RuntimeConfig

__all__ = ["PRICE_STORE_UNAVAILABLE", "ledger_price_table", "list_stored_snapshots"]

PRICE_STORE_UNAVAILABLE: Final = "price_snapshot_store_unavailable"
_LOCAL_COSMOS_DEFAULT: Final = "https://127.0.0.1:8081"
_TIMEOUT_SECONDS: Final = 15.0
_log = logging.getLogger("neurosphere_workers.admin_platform")


async def list_stored_snapshots(cfg: RuntimeConfig) -> list[PriceSnapshot]:
    """Every stored snapshot, read through the backend seam (a thread, never the event loop)."""
    load = select_worker_backends(cfg.settings).port(
        WorkerPortName.price_snapshot_loader,
        cfg.settings,
        database=cfg.store.database,
        cosmos_account=cfg.store.cosmos_account,
        local_endpoint=_LOCAL_COSMOS_DEFAULT,
    )
    snapshots: list[PriceSnapshot] = await load()
    return snapshots


async def ledger_price_table(cfg: RuntimeConfig, file_path: Any = None) -> PriceTable:
    """Stored snapshots (this cloud) merged with the file table.

    ``file_path`` defaults to ``NS_LEDGER_PRICE_TABLE_FILE``. A store failure leaves the file table
    (one log line, reason code only). Equal ids with different content raise
    ``PriceVersionConflictError`` (``price_version_conflict``): never a silent pick.
    """
    path = file_path if file_path is not None else LedgerSettings().price_table_file
    file_table = load_price_table(path)
    try:
        snapshots = await asyncio.wait_for(list_stored_snapshots(cfg), _TIMEOUT_SECONDS)
    except PortUnavailableError:
        raise  # no backend for this platform is a refusal to start, not a store outage
    except Exception:
        _log.warning(
            "stored price snapshots unavailable; using the file price table",
            extra={
                "event": "worker.price_snapshot_store_unavailable",
                "reason": PRICE_STORE_UNAVAILABLE,
            },
        )
        return file_table
    table = merge_price_tables(snapshots, file_table, cloud=cfg.cloud)
    _log.info(
        "ledger price table resolved",
        extra={
            "event": "worker.ledger_price_table",
            "stored_snapshots": len(snapshots),
            "versions": len(table.versions),
        },
    )
    return table
