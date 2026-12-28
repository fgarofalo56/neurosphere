"""What every Kafka client of this package shares: transport options and lazy lifetime."""

from __future__ import annotations

import asyncio
import logging
import ssl
from collections.abc import Callable, Sequence
from typing import Any, Final

from aiokafka import errors as kafka
from aiokafka.abc import AbstractTokenProvider
from neurosphere_core.errors import DependencyTransientError
from neurosphere_core.platform.errors import PortUnavailableError

from neurosphere_adapters_kafka.errors import breaks_producer
from neurosphere_adapters_kafka.settings import KafkaSettings

__all__ = [
    "STOP_TIMEOUT_SECONDS",
    "HookTokenProvider",
    "LazyProducer",
    "OutgoingRecord",
    "connection_options",
    "quiet_client_logs",
    "stop_quietly",
]

logger = logging.getLogger("neurosphere.adapters.kafka")

STOP_TIMEOUT_SECONDS: Final = 10.0

#: ``(topic, value, key)``.
OutgoingRecord = tuple[str, bytes, bytes | None]


class HookTokenProvider(AbstractTokenProvider):
    """The ``KAFKA_AUTH`` hook (``async token() -> str``) as aiokafka's provider type.

    aiokafka asks for a token on every new connection. A failure must read as a broker that cannot
    be reached, which the clients retry; the hook's own error carries reason codes only.
    """

    def __init__(self, source: Any) -> None:
        self._source = source

    async def token(self) -> str:  # pyright: ignore[reportIncompatibleMethodOverride]
        # The base class returns None by annotation and a str by contract.
        try:
            return str(await self._source.token())
        except Exception:  # noqa: S110 - raised below, without the cause on the chain
            pass
        raise kafka.KafkaConnectionError("the broker sign-in is unavailable")


def quiet_client_logs() -> None:
    """aiokafka logs record keys and values at DEBUG: keep its logger at WARNING or stricter."""
    library = logging.getLogger("aiokafka")
    if library.getEffectiveLevel() < logging.WARNING:
        library.setLevel(logging.WARNING)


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


async def abandon_producer(producer: Any, seconds: float = STOP_TIMEOUT_SECONDS) -> None:
    """Stop a producer without waiting for the broker to take what it still holds.

    ``AIOKafkaProducer.stop()`` flushes first, which never ends during an outage, and cancelling it
    leaves the sender and flush tasks running. So the sender is stopped first and the queued
    records are failed, after which ``stop()`` has nothing to wait for. Both are private to
    aiokafka (pinned); a test fails if an upgrade renames them.
    """
    sender = getattr(getattr(producer, "_sender", None), "sender_task", None)
    if sender is not None:
        # The first cancel lets a request in flight finish; the second cancels that too.
        for _ in range(2):
            if sender.done():
                break
            sender.cancel()
            await asyncio.wait({sender}, timeout=seconds)
    accumulator = getattr(producer, "_message_accumulator", None)
    if accumulator is not None:
        _fail_queued(accumulator)
    await stop_quietly(producer, seconds)


def _fail_queued(accumulator: Any) -> None:
    """``fail_all`` without the two event-loop errors it logs for records still queued."""
    queued = [batch for batches in accumulator._batches.values() for batch in batches]
    # A batch queued for a retry keeps a callback that removes it from the pending set.
    accumulator._pending_batches.update(queued)
    accumulator.fail_all(kafka.ProducerClosed())
    for batch in queued:
        batch._drain_waiter.exception()  # nothing else reads it once the sender has stopped


class _Held:
    """One started producer and what still depends on it."""

    def __init__(self, producer: Any) -> None:
        self.producer = producer
        self.calls = 0
        self.pending: set[asyncio.Future[Any]] = set()
        self.idle = asyncio.Event()
        self.idle.set()

    def enter(self) -> None:
        self.calls += 1
        self.idle.clear()

    def leave(self) -> None:
        self.calls -= 1
        self._check()

    def track(self, delivery: asyncio.Future[Any]) -> None:
        self.pending.add(delivery)
        delivery.add_done_callback(self._settled)

    def _settled(self, delivery: asyncio.Future[Any]) -> None:
        self.pending.discard(delivery)
        if not delivery.cancelled():
            delivery.exception()  # seen, also when the caller was cancelled
        self._check()

    def _check(self) -> None:
        if not self.calls and not self.pending:
            self.idle.set()


class LazyProducer:
    """One producer, built and started on first use (factories may run outside an event loop).

    A producer that broke or timed out is retired and a new one is built on the next use. The new
    one is not built before the old one is stopped, so a key is never sent by two producers at once
    and at most one producer's buffer is ever held.
    """

    def __init__(
        self, build: Callable[[], Any], *, settle_seconds: float = STOP_TIMEOUT_SECONDS
    ) -> None:
        self._build = build
        self._settle_seconds = settle_seconds
        self._lock = asyncio.Lock()
        self._held: _Held | None = None
        self._retiring: asyncio.Task[None] | None = None
        self._closed = False

    def _refuse_when_closed(self) -> None:
        if self._closed:
            raise DependencyTransientError("the Kafka client is closed", reason="kafka_closed")

    async def _enter(self) -> _Held:
        self._refuse_when_closed()
        held = self._held
        if held is None:
            async with self._lock:
                self._refuse_when_closed()
                await self._retired()
                held = self._held
                if held is None:
                    quiet_client_logs()
                    producer = self._build()
                    try:
                        await producer.start()
                    except BaseException:  # also a cancelled or timed-out start
                        await stop_quietly(producer)
                        raise
                    held = self._held = _Held(producer)
                held.enter()  # still under the lock: nothing has awaited since it was read
                return held
        held.enter()  # no await since ``held`` was read, so it cannot have been retired
        return held

    async def _retired(self) -> None:
        """Wait for the last retired producer to be stopped; a cancelled caller leaves it going."""
        if self._retiring is not None:
            await asyncio.wait([self._retiring])  # never cancels or raises
            self._retiring = None

    async def deliver(self, records: Sequence[OutgoingRecord], seconds: float) -> None:
        """Send in order and wait for every acknowledgement, ``seconds`` at most in total.

        A failure is raised after all sends have settled. ``TimeoutError`` retires the producer:
        records it still queues are dropped when it stops; one already on the wire may still
        arrive, and so may a retry by the caller (at-least-once).
        """
        held: _Held | None = None
        try:
            async with asyncio.timeout(seconds):
                held = await self._enter()
                await self._send(held, records)
        except TimeoutError:
            if held is not None:
                self._retire(held)
            raise
        finally:
            if held is not None:
                held.leave()

    async def _send(self, held: _Held, records: Sequence[OutgoingRecord]) -> None:
        deliveries: list[asyncio.Future[Any]] = []
        failure: BaseException | None = None
        # Enqueued one by one, in order: the idempotent producer keeps that order per key.
        for topic, value, key in records:
            try:
                delivery = await held.producer.send(topic, value=value, key=key)
            except Exception as exc:
                # Stop here, so no later record of a key overtakes the refused one.
                failure = exc
                if breaks_producer(exc, delivered=False):
                    self._retire(held)
                break
            held.track(delivery)
            deliveries.append(delivery)
        if deliveries:
            # wait, not gather: cancelling us must not cancel the delivery futures.
            await asyncio.wait(deliveries)
        for delivery in deliveries:
            error = delivery.exception()
            if error is not None:
                failure = failure or error
                if breaks_producer(error, delivered=True):
                    self._retire(held)
        if failure is not None:
            raise failure

    def _retire(self, held: _Held) -> None:
        """Take ``held`` out of use, once, however many calls report it."""
        if self._held is not held:
            return
        self._held = None
        logger.warning("replacing a Kafka producer", extra={"event": "kafka.producer_retired"})
        self._retiring = asyncio.create_task(self._discard(held))

    async def _discard(self, held: _Held) -> None:
        try:
            async with asyncio.timeout(self._settle_seconds):
                await held.idle.wait()
        except TimeoutError:
            pass  # what is left is failed by the stop below
        await abandon_producer(held.producer)

    async def close(self) -> None:
        self._closed = True
        async with self._lock:
            await self._retired()
            held, self._held = self._held, None
            if held is not None:
                await self._discard(held)
