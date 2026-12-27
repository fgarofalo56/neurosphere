"""Kafka SIEM sink: one already-redacted audit event per record.

Failures propagate to ``SiemExporter``, which counts them and never fails the append. A timeout
stays a ``TimeoutError`` so the exporter reports it as one. Nothing here logs the payload.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from typing import Any, Final

from aiokafka import AIOKafkaProducer
from aiokafka.abc import AbstractTokenProvider

from neurosphere_adapters_kafka.connection import (
    STOP_TIMEOUT_SECONDS,
    LazyProducer,
    connection_options,
)
from neurosphere_adapters_kafka.errors import translate_kafka_error
from neurosphere_adapters_kafka.settings import KafkaSettings

__all__ = ["DEFAULT_SEND_TIMEOUT_SECONDS", "KafkaSiemSink"]

DEFAULT_SEND_TIMEOUT_SECONDS: Final = 10.0


def _body(event: Mapping[str, Any]) -> bytes:
    # The same bytes the Event Hubs sink sends, so SIEM parsers need one rule.
    return json.dumps(event, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


class KafkaSiemSink:
    name = "kafka"

    def __init__(
        self,
        settings: KafkaSettings,
        *,
        token_provider: AbstractTokenProvider | None = None,
        producer_factory: Callable[..., Any] = AIOKafkaProducer,
        send_timeout_seconds: float = DEFAULT_SEND_TIMEOUT_SECONDS,
    ) -> None:
        if send_timeout_seconds <= 0:
            raise ValueError("send_timeout_seconds must be positive")
        options = connection_options(settings, token_provider)
        self._topic = settings.siem_topic
        self._timeout = send_timeout_seconds
        self._client = LazyProducer(
            lambda: producer_factory(**options, acks="all", enable_idempotence=True),
            settle_seconds=min(STOP_TIMEOUT_SECONDS, send_timeout_seconds),
        )

    async def emit(self, event: Mapping[str, Any]) -> None:
        body = _body(event)
        # The bound covers the first start too: an audit append must not wait on the broker.
        try:
            await self._client.deliver([(self._topic, body, None)], self._timeout)
        except TimeoutError:
            raise  # the exporter reports a timeout as one
        except Exception as exc:
            mapped = translate_kafka_error(exc)
            if mapped is None:
                raise
            raise mapped from None

    async def close(self) -> None:
        await self._client.close()
