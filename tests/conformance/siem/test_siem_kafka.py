"""PRP-92 item 4: the shared SIEM checks over ``KafkaSiemSink`` on a real broker.

An unreachable destination is a local port, never a stopped container: one that refuses the
connection (a broker error) and one that accepts it and never answers (a timeout). The broker
itself comes from ``eventstream/kafka_support.py``.
"""

from __future__ import annotations

import asyncio
import contextlib
import importlib.util
import socket
import sys
from collections.abc import AsyncIterator, Mapping
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from neurosphere_adapters_kafka.settings import KafkaSettings
from neurosphere_adapters_kafka.siem import KafkaSiemSink
from neurosphere_core.audit.siem import SiemSink
from neurosphere_core.errors import PayloadTooLargeError

pytestmark = pytest.mark.portable

_HERE = Path(__file__).resolve()


def _load(name: str, path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


checks: Any = _load("conformance_siem_checks_kafka", _HERE.with_name("checks.py"))
# Under the name the eventstream suites import, so the session probes the broker only once.
support: Any = sys.modules.get("kafka_support") or _load(
    "kafka_support", _HERE.parents[1] / "eventstream" / "kafka_support.py"
)

_SEND_TIMEOUT = 2.0


class KafkaSiemHarness:
    def __init__(self, broker: Any, topic: str, dead_port: int) -> None:
        self._broker = broker
        self.topic = topic
        self._dead_port = dead_port
        self.sinks: list[KafkaSiemSink] = []

    def _sink(self, settings: KafkaSettings, timeout: float) -> KafkaSiemSink:
        sink = KafkaSiemSink(settings, send_timeout_seconds=timeout)
        self.sinks.append(sink)
        return sink

    def new_sink(self) -> SiemSink:
        return self._sink(support.kafka_settings(siem_topic=self.topic), 10.0)

    def new_unreachable_sink(self) -> SiemSink:
        settings = KafkaSettings(
            environment="local",
            bootstrap_servers=f"127.0.0.1:{self._dead_port}",
            siem_topic=self.topic,
        )
        return self._sink(settings, _SEND_TIMEOUT)

    async def received(self, count: int) -> list[bytes]:
        records = await self._broker.read_all(self.topic, count)
        return [r.value for r in records]

    async def close(self) -> None:
        for sink in self.sinks:
            await sink.close()


@pytest.fixture
def refused_port() -> Any:
    """Bound but not listening: connections are refused, and nothing else can take the port."""
    with socket.socket() as held:
        held.bind(("127.0.0.1", 0))
        yield held.getsockname()[1]


@pytest.fixture
def silent_port() -> Any:
    """Listening and never answering: the connection opens and every request hangs."""
    with socket.socket() as held:
        held.bind(("127.0.0.1", 0))
        held.listen(16)
        yield held.getsockname()[1]


@contextlib.asynccontextmanager
async def _harness(dead_port: int, **configs: str) -> AsyncIterator[KafkaSiemHarness]:
    async with support.cluster() as broker:
        # One partition, so the order of the records is the order of the events.
        topic = await broker.topic("siem", partitions=1, configs=configs or None)
        made = KafkaSiemHarness(broker, topic, dead_port)
        try:
            yield made
        finally:
            await made.close()


@pytest.mark.parametrize("name", sorted(checks.CHECKS))
async def test_kafka_sink_passes(name: str, refused_port: int) -> None:
    async with asyncio.timeout(support.HARD_TIMEOUT), _harness(refused_port) as harness:
        await checks.CHECKS[name](harness)


@pytest.mark.parametrize(
    "name", ["unreachable_destination_raises", "exporter_isolates_a_failing_sink"]
)
async def test_a_broker_that_never_answers_times_out(name: str, silent_port: int) -> None:
    async with asyncio.timeout(support.HARD_TIMEOUT), _harness(silent_port) as harness:
        await checks.CHECKS[name](harness)


async def test_timeout_is_reported_as_a_timeout(silent_port: int) -> None:
    async with asyncio.timeout(support.HARD_TIMEOUT), _harness(silent_port) as harness:
        sink = harness.new_unreachable_sink()
        with pytest.raises(TimeoutError):
            await sink.emit({"event_type": "conformance"})


async def test_a_record_the_broker_refuses_raises(refused_port: int) -> None:
    async with (
        asyncio.timeout(support.HARD_TIMEOUT),
        _harness(refused_port, **{"max.message.bytes": "2000"}) as harness,
    ):
        sink = harness.new_sink()
        with pytest.raises(PayloadTooLargeError):
            await sink.emit({"filler": "z" * 5_000})
        await sink.emit({"filler": "small"})
        assert await harness.received(1) == [b'{"filler":"small"}']


class _Swallowing:
    """Broken twin: hides every delivery failure from the caller."""

    name = "swallowing"

    def __init__(self, inner: SiemSink) -> None:
        self._inner = inner

    async def emit(self, event: Mapping[str, Any]) -> None:
        with contextlib.suppress(Exception):
            await self._inner.emit(event)


class _SwallowingHarness(KafkaSiemHarness):
    def new_unreachable_sink(self) -> SiemSink:
        return _Swallowing(super().new_unreachable_sink())


@pytest.mark.parametrize(
    ("name", "violation"),
    [
        ("unreachable_destination_raises", "must raise"),
        ("exporter_isolates_a_failing_sink", "the failing sink was not counted"),
    ],
)
async def test_swallowing_twin_fails(name: str, violation: str, refused_port: int) -> None:
    async with asyncio.timeout(support.HARD_TIMEOUT), _harness(refused_port) as harness:
        broken = _SwallowingHarness(harness._broker, harness.topic, refused_port)
        try:
            with pytest.raises(AssertionError, match=violation):
                await checks.CHECKS[name](broken)
        finally:
            await broken.close()
