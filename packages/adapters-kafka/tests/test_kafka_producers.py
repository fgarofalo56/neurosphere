"""KafkaPublisher and KafkaSiemSink over a stub producer."""

from __future__ import annotations

import asyncio
import gc
import json
import logging
from collections.abc import Callable
from typing import Any

import pytest
from aiokafka import AIOKafkaProducer, TopicPartition
from aiokafka import errors as kafka
from neurosphere_adapters_kafka.connection import abandon_producer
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
        self.send_errors: dict[int, BaseException] = {}  # by attempt number
        self.delivery_errors: list[BaseException] = []
        self.attempts = 0
        self.auto_ack = True
        self.starts = 0
        self.stopped = False
        self.start_error: BaseException | None = None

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

    async def send(self, topic: str, value: bytes, key: bytes | None = None) -> asyncio.Future[Any]:
        attempt = self.attempts
        self.attempts += 1
        if attempt in self.send_errors:
            raise self.send_errors[attempt]
        self.sent.append((topic, value, key))
        future: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        if self.delivery_errors:
            future.set_exception(self.delivery_errors.pop(0))
        elif self.auto_ack:
            future.set_result(None)
        self.futures.append(future)
        return future


class Producers:
    """A factory that hands out a new stub every time, as a replaced producer must be."""

    def __init__(self, **defaults: Any) -> None:
        self.defaults = defaults
        self.built: list[StubProducer] = []

    def factory(self, **options: Any) -> StubProducer:
        stub = StubProducer()
        for name, value in self.defaults.items():
            setattr(stub, name, value)
        self.built.append(stub)
        return stub.factory(**options)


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


async def until(condition: Callable[[], object]) -> None:
    async with asyncio.timeout(5):
        while not condition():  # noqa: ASYNC110 - polling stub state
            await asyncio.sleep(0.002)


def unacked() -> Producers:
    return Producers(auto_ack=False)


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
    assert stub.attempts == 2, "nothing is sent after the refused record"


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
    stub.auto_ack = False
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


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (kafka.MessageSizeTooLargeError("broker-text"), PayloadTooLargeError),
        (kafka.TopicAuthorizationFailedError("broker-text"), ForbiddenError),
        (kafka.OutOfOrderSequenceNumber("broker-text"), DependencyTransientError),
        (kafka.InvalidProducerEpoch("broker-text"), DependencyTransientError),
        (kafka.ProducerFenced("broker-text"), DependencyTransientError),
    ],
)
async def test_a_refused_delivery_replaces_the_producer(
    error: BaseException, expected: type[NeuroSphereError]
) -> None:
    producers = Producers()
    publisher = KafkaPublisher(settings(), producer_factory=producers.factory)
    await publisher.publish([message("e1")])
    producers.built[0].delivery_errors = [error]
    with pytest.raises(expected):
        await publisher.publish([message("e2")])
    await publisher.publish([message("e3")])
    assert len(producers.built) == 2
    assert producers.built[0].stopped
    assert len(producers.built[1].sent) == 1
    await publisher.close()


async def test_a_record_too_large_for_the_client_keeps_the_producer() -> None:
    producers = Producers(send_errors={0: kafka.MessageSizeTooLargeError("x")})
    publisher = KafkaPublisher(settings(), producer_factory=producers.factory)
    with pytest.raises(PayloadTooLargeError):
        await publisher.publish([message("e1")])
    await publisher.publish([message("e2")])
    assert len(producers.built) == 1
    await publisher.close()


async def test_concurrent_publishes_retire_once_and_the_new_producer_waits_its_turn() -> None:
    producers = unacked()
    publisher = KafkaPublisher(settings(), producer_factory=producers.factory)
    refused = asyncio.create_task(publisher.publish([message("e1")]))
    innocent = asyncio.create_task(publisher.publish([message("e2")]))
    await until(lambda: producers.built and len(producers.built[0].futures) == 2)
    old = producers.built[0]
    old.futures[0].set_exception(kafka.MessageSizeTooLargeError("x"))
    with pytest.raises(PayloadTooLargeError):
        await refused
    later = asyncio.create_task(publisher.publish([message("e3")]))
    await asyncio.sleep(0.05)
    assert len(producers.built) == 1, "the old producer still has a send in flight"
    assert not old.stopped
    old.futures[1].set_exception(kafka.OutOfOrderSequenceNumber("x"))
    with pytest.raises(DependencyTransientError):
        await innocent
    await until(lambda: len(producers.built) == 2 and producers.built[1].futures)
    assert old.stopped
    producers.built[1].futures[0].set_result(None)
    await later
    assert len(producers.built) == 2
    assert not producers.built[1].stopped, "a late report must not retire the new producer"
    await publisher.close()


async def test_an_outage_is_bounded_and_keeps_only_one_producer() -> None:
    producers = unacked()
    publisher = KafkaPublisher(
        settings(), producer_factory=producers.factory, publish_timeout_seconds=0.05
    )
    before = asyncio.all_tasks()
    for round_number in range(4):
        with pytest.raises(DependencyTransientError) as caught:
            await asyncio.wait_for(publisher.publish([message(f"e{round_number}")]), 5)
        assert caught.value.reason == "kafka_unavailable"
        assert sum(not stub.stopped for stub in producers.built) <= 1
        await until(lambda: producers.built[-1].stopped)
    await publisher.close()
    assert len(producers.built) == 4
    assert all(stub.stopped for stub in producers.built)
    assert asyncio.all_tasks() == before


async def test_the_bound_covers_a_start_that_never_returns() -> None:
    class Hanging(StubProducer):
        async def start(self) -> None:
            await asyncio.Event().wait()

    stub = Hanging()
    publisher = KafkaPublisher(
        settings(), producer_factory=stub.factory, publish_timeout_seconds=0.05
    )
    with pytest.raises(DependencyTransientError):
        await asyncio.wait_for(publisher.publish([message("e1")]), 5)
    assert stub.stopped
    await publisher.close()


async def test_siem_replaces_a_refused_producer() -> None:
    producers = Producers()
    sink = KafkaSiemSink(settings(), producer_factory=producers.factory)
    await sink.emit({"a": 1})
    producers.built[0].delivery_errors = [kafka.MessageSizeTooLargeError("x")]
    with pytest.raises(PayloadTooLargeError):
        await sink.emit({"a": 2})
    await sink.emit({"a": 3})
    assert len(producers.built) == 2
    await sink.close()


def test_publish_timeout_must_be_positive() -> None:
    with pytest.raises(ValueError, match="positive"):
        KafkaPublisher(settings(), publish_timeout_seconds=0)


async def test_the_aiokafka_internals_the_stop_relies_on_exist() -> None:
    producer = AIOKafkaProducer(bootstrap_servers="127.0.0.1:1")
    try:
        assert hasattr(producer._sender, "sender_task")  # pyright: ignore[reportAttributeAccessIssue,reportUnknownMemberType,reportUnknownArgumentType,reportPrivateUsage]
        assert callable(producer._message_accumulator.fail_all)  # pyright: ignore[reportAttributeAccessIssue,reportUnknownMemberType,reportPrivateUsage]
    finally:
        await producer.stop()


@pytest.mark.parametrize(
    ("root_level", "library_level", "expected"),
    [
        (logging.DEBUG, logging.NOTSET, logging.WARNING),
        (logging.WARNING, logging.DEBUG, logging.WARNING),
        (logging.DEBUG, logging.ERROR, logging.ERROR),
        (logging.ERROR, logging.NOTSET, logging.ERROR),
    ],
)
async def test_the_client_library_never_logs_below_warning(
    caplog: pytest.LogCaptureFixture, root_level: int, library_level: int, expected: int
) -> None:
    library = logging.getLogger("aiokafka")
    was = library.level
    try:
        caplog.set_level(root_level)
        library.setLevel(library_level)
        publisher = KafkaPublisher(settings(), producer_factory=StubProducer().factory)
        await publisher.publish([message("e1")])
        assert library.getEffectiveLevel() == expected
        await publisher.close()
    finally:
        library.setLevel(was)


async def test_abandoning_fails_queued_records_without_event_loop_errors() -> None:
    """One record never drained and one waiting for a retry, as an outage leaves them."""
    loop = asyncio.get_running_loop()
    reported: list[dict[str, Any]] = []
    previous = loop.get_exception_handler()
    loop.set_exception_handler(lambda _, context: reported.append(context))
    try:
        producer: Any = AIOKafkaProducer(bootstrap_servers="127.0.0.1:1")
        accumulator = producer._message_accumulator
        retried = await accumulator.add_message(TopicPartition("t", 0), None, b"v", 1)
        accumulator.reenqueue(accumulator._pop_batch(TopicPartition("t", 0)))
        fresh = await accumulator.add_message(TopicPartition("t", 1), None, b"v", 1)
        await abandon_producer(producer, 1)
        for delivery in (retried, fresh):
            assert isinstance(delivery.exception(), kafka.ProducerClosed)
        del accumulator, producer, delivery, retried, fresh
        gc.collect()
        await asyncio.sleep(0.01)
    finally:
        loop.set_exception_handler(previous)
    assert reported == []
