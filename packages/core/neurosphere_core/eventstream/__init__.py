"""Neutral event-stream consumer port and its in-memory implementation (PRP-88)."""

from __future__ import annotations

from neurosphere_core.eventstream.coerce import as_event_consumer
from neurosphere_core.eventstream.memory import InMemoryEventConsumer, InMemoryEventStream
from neurosphere_core.eventstream.ports import (
    BatchHandler,
    ConsumedEvent,
    EventBatch,
    EventConsumer,
)

__all__ = [
    "BatchHandler",
    "ConsumedEvent",
    "EventBatch",
    "EventConsumer",
    "InMemoryEventConsumer",
    "InMemoryEventStream",
    "as_event_consumer",
]
