"""Shared pieces of the Kafka conformance suites (PRP-92 item 4).

Broker: ``docker compose -f infra/compose/portable/kafka.yml up -d --wait``, or point
``NS_PORTABLE_KAFKA_BOOTSTRAP`` at another one. Without a broker the tests skip, unless
``NS_PORTABLE_KAFKA_REQUIRED=1``: then they fail, so CI can never pass by skipping.

Every test uses its own topics and consumer-group prefix. The topics are deleted afterwards; the
groups expire on the broker (the client has no call to delete them).
"""

from __future__ import annotations

import asyncio
import functools
import os
import socket
import uuid
from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import asynccontextmanager
from typing import Any, Final

import pytest
from aiokafka import AIOKafkaConsumer, AIOKafkaProducer, TopicPartition
from aiokafka.admin import AIOKafkaAdminClient, NewTopic
from neurosphere_adapters_kafka.consumer import KafkaEventConsumer
from neurosphere_adapters_kafka.settings import KafkaSettings

_START: Final = "docker compose -f infra/compose/portable/kafka.yml up -d --wait"

PARTITIONS: Final = 4
#: A stuck rebalance or a lost batch fails the test instead of hanging the run.
HARD_TIMEOUT: Final = 45.0
#: How long one wait for a broker-side effect may take.
WAIT: Final = 15.0


def bootstrap() -> str:
    return os.environ.get("NS_PORTABLE_KAFKA_BOOTSTRAP") or "127.0.0.1:29092"


@functools.cache
def _answers(address: str) -> bool:
    """Probed once per session: a refused connect alone takes about 2 s on Windows."""
    host, _, port = address.rpartition(":")
    try:
        socket.create_connection((host, int(port)), timeout=3).close()
    except OSError:
        return False
    return True


def require_broker() -> str:
    """The broker address; skips (or fails, when required) if nothing answers there."""
    address = bootstrap()
    if not _answers(address):
        message = f"no Kafka broker at {address}; start it with: {_START}"
        if os.environ.get("NS_PORTABLE_KAFKA_REQUIRED", "0") not in ("", "0", "false"):
            pytest.fail(message, pytrace=False)
        pytest.skip(message)
    return address


def kafka_settings(**values: Any) -> KafkaSettings:
    return KafkaSettings(environment="local", bootstrap_servers=bootstrap(), **values)


def fast_consumer(
    settings: KafkaSettings, group: str, *, consumer_factory: Callable[..., Any] = AIOKafkaConsumer
) -> KafkaEventConsumer:
    """The real adapter with short group timings, so joins and failures take milliseconds."""
    return KafkaEventConsumer(
        settings,
        group_id=group,
        consumer_factory=consumer_factory,
        session_timeout_ms=3_000,
        heartbeat_interval_ms=200,
        max_poll_interval_ms=20_000,
        backoff_base_seconds=0.05,
        backoff_max_seconds=0.2,
    )


async def eventually(condition: Callable[[], Any], what: str, seconds: float = WAIT) -> None:
    """Poll ``condition`` (sync or async) until it is truthy, with a deadline."""
    try:
        async with asyncio.timeout(seconds):
            while True:
                result = condition()
                if asyncio.iscoroutine(result):
                    result = await result
                if result:
                    return
                await asyncio.sleep(0.02)
    except TimeoutError:
        raise AssertionError(f"timed out waiting for {what}") from None


class Cluster:
    """Admin and producer clients of one test, and the names it created."""

    def __init__(self, admin: Any, producer: Any) -> None:
        self.admin = admin
        self.producer = producer
        self.prefix = f"ns-conf-{uuid.uuid4().hex[:12]}"
        self._topics: list[str] = []

    def group(self, name: str) -> str:
        return f"{self.prefix}-{name}"

    async def topic(
        self, name: str, *, partitions: int = PARTITIONS, configs: dict[str, str] | None = None
    ) -> str:
        topic = f"{self.prefix}-{name}"
        new = NewTopic(topic, partitions, 1, topic_configs=configs or {})
        await self.admin.create_topics([new])
        self._topics.append(topic)

        async def known() -> bool:
            described = await self.admin.describe_topics([topic])
            found = described[0]["partitions"]
            return len(found) == partitions and all(p["leader"] >= 0 for p in found)

        await eventually(known, f"topic {name} to have leaders")
        return topic

    async def send(
        self, topic: str, partition: int, bodies: Sequence[bytes], key: bytes | None = None
    ) -> None:
        for body in bodies:
            await self.producer.send_and_wait(topic, value=body, key=key, partition=partition)

    async def committed(self, group: str) -> dict[int, int]:
        """Partition number to committed offset, as the broker holds it."""
        offsets = await self.admin.list_consumer_group_offsets(group)
        return {tp.partition: meta.offset for tp, meta in offsets.items() if meta.offset >= 0}

    async def group_state(self, group: str) -> str:
        responses = await self.admin.describe_consumer_groups([group])
        return str(responses[0].groups[0][2])

    async def read_all(self, topic: str, count: int) -> list[Any]:
        """The first ``count`` records of a topic, read by a plain client without a group."""
        client = AIOKafkaConsumer(bootstrap_servers=bootstrap(), enable_auto_commit=False)
        await client.start()
        try:
            partitions = await self.admin.describe_topics([topic])
            assigned = [TopicPartition(topic, p["partition"]) for p in partitions[0]["partitions"]]
            client.assign(assigned)
            await client.seek_to_beginning(*assigned)
            records: list[Any] = []
            async with asyncio.timeout(WAIT):
                while len(records) < count:
                    for batch in (await client.getmany(timeout_ms=200)).values():
                        records.extend(batch)
            return records
        finally:
            await client.stop()

    async def cleanup(self) -> None:
        if self._topics:
            await self.admin.delete_topics(self._topics)


@asynccontextmanager
async def cluster() -> AsyncIterator[Cluster]:
    address = require_broker()
    admin = AIOKafkaAdminClient(bootstrap_servers=address)
    producer = AIOKafkaProducer(bootstrap_servers=address, acks="all")
    await admin.start()
    try:
        await producer.start()
        try:
            made = Cluster(admin, producer)
            try:
                yield made
            finally:
                await made.cleanup()
        finally:
            await producer.stop()
    finally:
        await admin.close()
