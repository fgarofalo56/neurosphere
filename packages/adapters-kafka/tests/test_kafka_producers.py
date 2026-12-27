"""KafkaPublisher and KafkaSiemSink over a stub producer."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

import pytest
from aiokafka import errors as kafka
from neurosphere_adapters_kafka.publisher import KafkaPublisher
from neurosphere_adapters_kafka.settings import KafkaSettings
from neurosphere_adapters_kafka.siem import KafkaSiemSink
from neurosphere_core.audit.siem import SiemExporter
from neurosphere_core.errors import (
    DependencyTransientError,
    ForbiddenError,
    InternalError,
    NeuroSphereError,
    PayloadTooLargeError,
)
from neurosphere_core.payload.wire import HubMessage
from neurosphere_core.platform.ports.events import EventPublisher


class StubProducer:
    def __init__(self) -> None:
        self.options: dict[str, Any] = {}
        self.sent: list[tuple[str, bytes, bytes | None]] = []
        self.futures: list[asyncio.Future[Any]] = []
        self.send_errors: dict[int, BaseException] = {}
        self.auto_ack = True
        self.starts = 0
        self.stopped = False
        self.start_error: BaseException | None = None
        self.hang = False

    def factory(self, **options: Any) -> StubProducer:
        self.options = options
        return self

    async def start(self) -> None:
        self.starts += 1
        await asyncio.sleep(0.01)
        if self.start_error is not None:
            raise self.start_error

    async def stop(self) -> None:
        self.stopped = True

    async def send(self, topic: str, value: bytes, key: bytes) -> asyncio.Future[Any]:
        if len(self.sent) in self.send_errors:
            raise self.send_errors[len(self.sent)]
        self.sent.append((topic, value, key))
        future: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        if self.auto_ack:
            future.set_result(None)
        self.futures.append(future)
        return future

    async def send_and_wait(self, topic: str, value: bytes) -> None:
        if self.hang:
            await asyncio.Event().wait()
        if self.send_errors:
            raise self.send_errors[0]
        self.sent.append((topic, value, None))


def settings() -> KafkaSettings:
    return KafkaSettings(environment="local", bootstrap_servers="127.0.0.1:29092")


def message(event_id: str, source: str = "s1") -> HubMessage:
    return HubMessage(
        kind="telemetry",  # pyright: ignore[reportArgumentType]
        event_id=event_id,
        cloud="commercial",
        customer_id="c1",
        source_id=source,
        producer_id="p1",
        received_at="2026-01-01T00:00:00Z",
        data={},
    )


async def test_publish_shape_order_and_producer_options() -> None:
    stub = StubProducer()
    publisher = KafkaPublisher(settings(), producer_factory=stub.factory)
    assert isinstance(publisher, EventPublisher)
    messages = [message("e1"), message("e2", "s2"), message("e3")]
    await publisher.publish(messages)
    assert stub.sent == [("telemetry", m.to_bytes(), m.partition_key().encode()) for m in messages]
    assert stub.options["acks"] == "all"
    assert stub.options["enable_idempotence"] is True
    await publisher.close()
    assert stub.stopped


async def test_nothing_to_publish_starts_no_producer() -> None:
    stub = StubProducer()
    await KafkaPublisher(settings(), producer_factory=stub.factory).publish([])
    assert stub.starts == 0


async def test_concurrent_first_use_starts_one_producer() -> None:
    stub = StubProducer()
    publisher = KafkaPublisher(settings(), producer_factory=stub.factory)
    await asyncio.gather(*(publisher.publish([message(f"e{i}")]) for i in range(5)))
    assert stub.starts == 1


async def test_publish_waits_for_every_ack_and_raises_after_all_settled() -> None:
    stub = StubProducer()
    stub.auto_ack = False
    publisher = KafkaPublisher(settings(), producer_factory=stub.factory)
    task = asyncio.create_task(publisher.publish([message("e1"), message("e2", "s2")]))
    async with asyncio.timeout(5):
        while len(stub.futures) < 2:  # noqa: ASYNC110
            await asyncio.sleep(0.002)
    stub.futures[0].set_exception(kafka.RequestTimedOutError("broker-text"))
    await asyncio.sleep(0.02)
    assert not task.done(), "a failure must not orphan the other sends"
    stub.futures[1].set_result(None)
    with pytest.raises(DependencyTransientError) as caught:
        await task
    assert "broker-text" not in str(caught.value)


async def test_cancelled_publish_leaves_the_deliveries_running() -> None:
    stub = StubProducer()
    stub.auto_ack = False
    publisher = KafkaPublisher(settings(), producer_factory=stub.factory)
    task = asyncio.create_task(publisher.publish([message("e1")]))
    async with asyncio.timeout(5):
        while not stub.futures:  # noqa: ASYNC110
            await asyncio.sleep(0.002)
    task.cancel()
    await asyncio.wait({task})
    assert task.cancelled()
    assert not stub.futures[0].cancelled()
    stub.futures[0].set_result(None)


async def test_a_refused_record_stops_the_batch_and_earlier_sends_are_awaited() -> None:
    stub = StubProducer()
    stub.send_errors = {1: kafka.MessageSizeTooLargeError("broker-text")}
    publisher = KafkaPublisher(settings(), producer_factory=stub.factory)
    with pytest.raises(PayloadTooLargeError):
        await publisher.publish([message("e1"), message("e2"), message("e3")])
    assert len(stub.sent) == 1, "nothing may overtake the refused record"


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (kafka.KafkaConnectionError("broker-host"), DependencyTransientError),
        (kafka.KafkaTimeoutError("broker-host"), DependencyTransientError),
        (kafka.NotEnoughReplicasError("broker-host"), DependencyTransientError),
        (OSError("broker-host"), DependencyTransientError),
        (kafka.TopicAuthorizationFailedError("broker-host"), ForbiddenError),
        (kafka.GroupAuthorizationFailedError("broker-host"), ForbiddenError),
        (kafka.ClusterAuthorizationFailedError("broker-host"), ForbiddenError),
        (kafka.MessageSizeTooLargeError("broker-host"), PayloadTooLargeError),
        (kafka.InvalidTopicError("broker-host"), InternalError),
    ],
)
async def test_broker_errors_map_to_the_taxonomy_without_broker_text(
    error: BaseException, expected: type[NeuroSphereError]
) -> None:
    stub = StubProducer()
    stub.send_errors = {0: error}
    publisher = KafkaPublisher(settings(), producer_factory=stub.factory)
    with pytest.raises(expected) as caught:
        await publisher.publish([message("e1")])
    assert "broker-host" not in str(caught.value)
    assert caught.value.__suppress_context__


async def test_failed_start_is_stopped_and_retried_next_time() -> None:
    stub = StubProducer()
    stub.start_error = kafka.KafkaConnectionError("broker-host")
    publisher = KafkaPublisher(settings(), producer_factory=stub.factory)
    with pytest.raises(DependencyTransientError):
        await publisher.publish([message("e1")])
    assert stub.stopped
    stub.start_error = None
    await publisher.publish([message("e1")])
    assert stub.starts == 2


async def test_publish_after_close_is_refused() -> None:
    stub = StubProducer()
    publisher = KafkaPublisher(settings(), producer_factory=stub.factory)
    await publisher.close()
    await publisher.close()
    with pytest.raises(DependencyTransientError):
        await publisher.publish([message("e1")])
    assert stub.starts == 0


async def test_siem_sends_one_stable_ascii_record_per_event() -> None:
    stub = StubProducer()
    sink = KafkaSiemSink(settings(), producer_factory=stub.factory)
    assert sink.name == "kafka"
    await sink.emit({"b": "é", "a": {"d": 1, "c": 2}})
    await sink.emit({"a": 1})
    assert [(topic, body) for topic, body, _ in stub.sent] == [
        ("neurosphere-audit", b'{"a":{"c":2,"d":1},"b":"\\u00e9"}'),
        ("neurosphere-audit", b'{"a":1}'),
    ]
    assert json.loads(stub.sent[0][1])["b"] == "é"
    assert stub.options["acks"] == "all"
    await sink.close()
    assert stub.stopped


async def test_siem_send_timeout_raises_timeout_error() -> None:
    stub = StubProducer()
    stub.hang = True
    sink = KafkaSiemSink(settings(), producer_factory=stub.factory, send_timeout_seconds=0.05)
    with pytest.raises(TimeoutError):
        await asyncio.wait_for(sink.emit({"a": 1}), 5)


async def test_siem_failure_is_isolated_by_the_exporter(caplog: pytest.LogCaptureFixture) -> None:
    stub = StubProducer()
    stub.send_errors = {0: kafka.TopicAuthorizationFailedError("broker-host")}
    sink = KafkaSiemSink(settings(), producer_factory=stub.factory)
    exporter = SiemExporter([sink])
    with caplog.at_level(logging.WARNING):
        await exporter.export_signal("test", {"route": "/x"})
    assert exporter.failures == 1
    assert "broker-host" not in caplog.text


def test_siem_send_timeout_must_be_positive() -> None:
    with pytest.raises(ValueError, match="positive"):
        KafkaSiemSink(settings(), send_timeout_seconds=0)
