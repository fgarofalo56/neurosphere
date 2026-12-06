"""Hub publishers. The edge publishes only through this protocol."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from typing import Any, Protocol

from azure.eventhub import EventData
from neurosphere_core.clients import translating
from neurosphere_core.payload import HubMessage

from neurosphere_api.ingest.settings import IngestSettings


class Publisher(Protocol):
    async def publish(self, messages: Sequence[HubMessage]) -> None: ...


class EventHubsPublisher:
    """Sends messages through an async ``EventHubProducerClient``.

    Build the producer with ``neurosphere_core.clients.create_eventhub_producer`` (the only
    place SDK clients are constructed) and register it with the caller's ``ClientLifetime``.
    Messages are grouped by partition key so each source keeps its order; SDK failures are
    translated to ``DependencyTransientError`` (or other taxonomy errors).

    Groups are sent concurrently up to ``concurrency`` (``NS_INGEST_PUBLISH_CONCURRENCY``,
    default 1 = sequential). Within one key the batches are always sent one after another.
    """

    def __init__(self, producer: Any, *, concurrency: int | None = None) -> None:
        self._producer = producer
        # None reads NS_INGEST_PUBLISH_CONCURRENCY (bootstrap builds the publisher without it).
        bound = IngestSettings().publish_concurrency if concurrency is None else concurrency
        if bound < 1:
            raise ValueError("concurrency must be positive")
        self._concurrency = bound
        #: Messages the hub accepted (send_batch returned). Survives a failed sibling group.
        self.published = 0

    async def publish(self, messages: Sequence[HubMessage]) -> None:
        by_key: dict[str, list[HubMessage]] = {}
        for msg in messages:
            by_key.setdefault(msg.partition_key(), []).append(msg)
        with translating():
            if self._concurrency == 1:
                for key, group in by_key.items():
                    await self._send_group(key, group)
                return
            gate = asyncio.Semaphore(self._concurrency)

            async def bounded(key: str, group: list[HubMessage]) -> None:
                async with gate:
                    await self._send_group(key, group)

            # return_exceptions: a failed group never cancels the others mid-send, so every
            # group that can be sent is sent and counted; the first failure is then raised.
            results = await asyncio.gather(
                *(bounded(key, group) for key, group in by_key.items()), return_exceptions=True
            )
            for result in results:
                if isinstance(result, BaseException):
                    raise result

    async def _send_group(self, key: str, group: list[HubMessage]) -> None:
        """Send one partition key's messages in order (batches go one after another)."""
        batch = await self._producer.create_batch(partition_key=key)
        in_batch = 0
        for msg in group:
            event = EventData(msg.to_bytes())
            try:
                batch.add(event)
            except ValueError:  # batch full: flush and start a new one
                await self._producer.send_batch(batch)
                self.published += in_batch
                batch = await self._producer.create_batch(partition_key=key)
                batch.add(event)
                in_batch = 0
            in_batch += 1
        if len(batch) > 0:
            await self._producer.send_batch(batch)
            self.published += in_batch


class InMemoryPublisher:
    """Test double that records what would have been published."""

    def __init__(self) -> None:
        self.messages: list[HubMessage] = []

    async def publish(self, messages: Sequence[HubMessage]) -> None:
        self.messages.extend(messages)
