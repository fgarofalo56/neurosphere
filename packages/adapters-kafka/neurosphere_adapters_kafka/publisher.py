"""Kafka ``EventPublisher``: keyed by ``partition_key()``, idempotent, ``acks=all``."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Sequence
from typing import Any

from aiokafka import AIOKafkaProducer
from aiokafka.abc import AbstractTokenProvider
from neurosphere_core.payload.wire import HubMessage

from neurosphere_adapters_kafka.connection import LazyProducer, connection_options
from neurosphere_adapters_kafka.errors import translating_kafka
from neurosphere_adapters_kafka.settings import KafkaSettings

__all__ = ["KafkaPublisher"]


def _retrieve(future: asyncio.Future[Any]) -> None:
    """Mark a delivery failure as seen, also when ``publish`` was cancelled."""
    if not future.cancelled():
        future.exception()


class KafkaPublisher:
    def __init__(
        self,
        settings: KafkaSettings,
        *,
        token_provider: AbstractTokenProvider | None = None,
        producer_factory: Callable[..., Any] = AIOKafkaProducer,
    ) -> None:
        options = connection_options(settings, token_provider)
        self._topic = settings.topic
        self._client = LazyProducer(
            lambda: producer_factory(**options, acks="all", enable_idempotence=True)
        )

    async def publish(self, messages: Sequence[HubMessage]) -> None:
        """Return only when every record is acknowledged; raise after all sends have settled."""
        if not messages:
            return
        with translating_kafka():
            producer = await self._client.get()
            deliveries: list[asyncio.Future[Any]] = []
            failure: BaseException | None = None
            # Enqueued one by one, in order: the idempotent producer keeps that order per key.
            for message in messages:
                try:
                    delivery = await producer.send(
                        self._topic,
                        value=message.to_bytes(),
                        key=message.partition_key().encode("utf-8"),
                    )
                except Exception as exc:
                    # Stop here, so no later record of a key overtakes the refused one.
                    failure = exc
                    break
                delivery.add_done_callback(_retrieve)
                deliveries.append(delivery)
            if deliveries:
                # wait, not gather: cancelling us must not cancel the delivery futures.
                await asyncio.wait(deliveries)
            for delivery in deliveries:
                failure = failure or delivery.exception()
            if failure is not None:
                raise failure

    async def close(self) -> None:
        await self._client.close()
