"""Event publisher port. Partition key is ``HubMessage.partition_key()`` (Kafka record key)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol, runtime_checkable

from neurosphere_core.payload.wire import HubMessage

__all__ = ["EventPublisher"]


@runtime_checkable
class EventPublisher(Protocol):
    async def publish(self, messages: Sequence[HubMessage]) -> None:
        """Publish ``messages``; each is keyed by ``message.partition_key()``."""
        ...
