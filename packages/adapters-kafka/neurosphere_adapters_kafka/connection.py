"""What every Kafka client of this package shares: transport options and lazy lifetime."""

from __future__ import annotations

import asyncio
import logging
import ssl
from collections.abc import Callable
from typing import Any, Final

from aiokafka.abc import AbstractTokenProvider
from neurosphere_core.errors import DependencyTransientError
from neurosphere_core.platform.errors import PortUnavailableError

from neurosphere_adapters_kafka.settings import KafkaSettings

__all__ = ["LazyProducer", "connection_options", "stop_quietly"]

logger = logging.getLogger("neurosphere.adapters.kafka")

STOP_TIMEOUT_SECONDS: Final = 10.0


def connection_options(
    settings: KafkaSettings, token_provider: AbstractTokenProvider | None
) -> dict[str, Any]:
    """Client keyword arguments. Outside ``local`` a token provider (PRP-94) is required."""
    if token_provider is None and settings.environment != "local":
        raise PortUnavailableError(
            "kafka_auth_unconfigured",
            "Kafka needs a token provider when NS_ENV is not local",
        )
    tls = settings.security_protocol == "ssl"
    options: dict[str, Any] = {
        "bootstrap_servers": settings.bootstrap_servers,
        "client_id": settings.client_id,
        "security_protocol": "SSL" if tls else "PLAINTEXT",
    }
    if tls:
        options["ssl_context"] = ssl.create_default_context()
    if token_provider is not None:
        options["security_protocol"] = "SASL_SSL" if tls else "SASL_PLAINTEXT"
        options["sasl_mechanism"] = "OAUTHBEARER"
        options["sasl_oauth_token_provider"] = token_provider
    return options


async def stop_quietly(client: Any, seconds: float = STOP_TIMEOUT_SECONDS) -> None:
    """``client.stop()`` with a bound: an unreachable broker must not hang a shutdown."""
    try:
        async with asyncio.timeout(seconds):
            await client.stop()
    except Exception as exc:
        logger.warning(
            "stopping a Kafka client failed",
            extra={"event": "kafka.stop_failed", "error_type": type(exc).__name__},
        )


class LazyProducer:
    """One producer, built and started on first use (factories may run outside an event loop)."""

    def __init__(self, build: Callable[[], Any]) -> None:
        self._build = build
        self._lock = asyncio.Lock()
        self._producer: Any = None
        self._closed = False

    def _refuse_when_closed(self) -> None:
        if self._closed:
            raise DependencyTransientError("the Kafka client is closed", reason="kafka_closed")

    async def get(self) -> Any:
        self._refuse_when_closed()
        if self._producer is None:
            async with self._lock:
                self._refuse_when_closed()
                if self._producer is None:
                    producer = self._build()
                    try:
                        await producer.start()
                    except BaseException:  # also a cancelled or timed-out start
                        await stop_quietly(producer)
                        raise
                    self._producer = producer
        return self._producer

    async def close(self) -> None:
        self._closed = True
        async with self._lock:
            producer, self._producer = self._producer, None
            if producer is not None:
                await stop_quietly(producer)
