"""Neutral event-stream consumer port and its in-memory implementation (PRP-88)."""

from __future__ import annotations

from neurosphere_core.eventstream.coerce import as_event_consumer
from neurosphere_core.eventstream.memory import InMemoryEventConsumer, InMemoryEventStream
from neurosphere_core.eventstream.notify import notify_committed
from neurosphere_core.eventstream.ports import (
    BatchCommitted,
    BatchHandler,
    ConsumedEvent,
    EventBatch,
    EventConsumer,
)

__all__ = [
    "BatchCommitted",
    "BatchHandler",
    "ConsumedEvent",
    "EventBatch",
    "EventConsumer",
    "InMemoryEventConsumer",
    "InMemoryEventStream",
    "as_event_consumer",
    "notify_committed",
]
