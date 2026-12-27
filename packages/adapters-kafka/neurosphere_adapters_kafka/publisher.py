"""Kafka ``EventPublisher``: keyed by ``partition_key()``, idempotent, ``acks=all``."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any, Final

from aiokafka import AIOKafkaProducer
from aiokafka.abc import AbstractTokenProvider
from neurosphere_core.payload.wire import HubMessage

from neurosphere_adapters_kafka.connection import (
    STOP_TIMEOUT_SECONDS,
    LazyProducer,
    connection_options,
)
from neurosphere_adapters_kafka.errors import translating_kafka
from neurosphere_adapters_kafka.settings import KafkaSettings

__all__ = ["DEFAULT_PUBLISH_TIMEOUT_SECONDS", "KafkaPublisher"]

#: Longest one ``publish`` may take, start and metadata included. The ingest edge sets no request
#: deadline of its own and aiokafka's idempotent producer never expires a batch, so without this a
#: request hangs for as long as the broker is down. 20 s is meant to answer (503) before the
#: 30 s and 60 s request timeouts common on gateways in front of the edge, and leaves room for a
#: partition leader election. The Event Hubs publisher relies on its SDK's own defaults, which
#: are longer (60 s per send, 3 retries).
DEFAULT_PUBLISH_TIMEOUT_SECONDS: Final = 20.0


class KafkaPublisher:
    def __init__(
        self,
        settings: KafkaSettings,
        *,
        token_provider: AbstractTokenProvider | None = None,
        producer_factory: Callable[..., Any] = AIOKafkaProducer,
        publish_timeout_seconds: float = DEFAULT_PUBLISH_TIMEOUT_SECONDS,
    ) -> None:
        if publish_timeout_seconds <= 0:
            raise ValueError("publish_timeout_seconds must be positive")
        options = connection_options(settings, token_provider)
        self._topic = settings.topic
        self._timeout = publish_timeout_seconds
        self._client = LazyProducer(
            lambda: producer_factory(**options, acks="all", enable_idempotence=True),
            settle_seconds=min(STOP_TIMEOUT_SECONDS, publish_timeout_seconds),
        )

    async def publish(self, messages: Sequence[HubMessage]) -> None:
        """Return only when every record is acknowledged; raise after all sends have settled.

        After ``publish_timeout_seconds`` this raises ``DependencyTransientError`` and replaces the
        producer: records still queued in it are discarded once it stops (within seconds), except
        those already sent to the broker, which may arrive late. The caller retries the whole call,
        so a record can arrive twice.
        """
        if not messages:
            return
        with translating_kafka():
            records = [
                (self._topic, m.to_bytes(), m.partition_key().encode("utf-8")) for m in messages
            ]
            await self._client.deliver(records, self._timeout)

    async def close(self) -> None:
        await self._client.close()
