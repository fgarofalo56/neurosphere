"""Outbox (PRP-07 C5): projection transport with per-sink checkpoints, plus the ledger sink."""

import importlib
from typing import TYPE_CHECKING, Any, Final

from neurosphere_workers.projections.outbox.mapping import RequestObservation, map_event
from neurosphere_workers.projections.outbox.models import (
    Cursor,
    OutboxEntry,
    StoredOutboxEntry,
    event_outbox_id,
    ledger_change_outbox_id,
)
from neurosphere_workers.projections.outbox.reader import (
    KNOWN_SINKS,
    SINK_AGGREGATES,
    SINK_CATALOG,
    OutboxReader,
    SinkHandler,
    SinkResult,
)
from neurosphere_workers.projections.outbox.sink import CostLedgerSink
from neurosphere_workers.projections.outbox.stores import (
    CheckpointStore,
    InMemoryCheckpointStore,
    InMemoryOutboxStore,
    OutboxStore,
)
from neurosphere_workers.projections.outbox.writer import OutboxWriter

if TYPE_CHECKING:
    from neurosphere_workers.projections.outbox.cosmos_stores import (
        CosmosCheckpointStore,
        CosmosOutboxStore,
    )

_MOVED: Final = frozenset({"CosmosOutboxStore", "CosmosCheckpointStore"})

__all__ = [
    "KNOWN_SINKS",
    "SINK_AGGREGATES",
    "SINK_CATALOG",
    "CheckpointStore",
    "CosmosCheckpointStore",
    "CosmosOutboxStore",
    "CostLedgerSink",
    "Cursor",
    "InMemoryCheckpointStore",
    "InMemoryOutboxStore",
    "OutboxEntry",
    "OutboxReader",
    "OutboxStore",
    "OutboxWriter",
    "RequestObservation",
    "SinkHandler",
    "SinkResult",
    "StoredOutboxEntry",
    "event_outbox_id",
    "ledger_change_outbox_id",
    "map_event",
]


def __getattr__(name: str) -> Any:
    """PEP 562 shim: the Cosmos stores load on first access (PRP-88 item 5)."""
    if name in _MOVED:
        return getattr(
            importlib.import_module("neurosphere_workers.projections.outbox.cosmos_stores"), name
        )
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
