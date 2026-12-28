"""PRP-92 item 6: ``configure_ingest_from_settings`` picks the publisher by platform.

No broker is needed except for the ``portable`` test, which posts one event to the ingest route
and reads it from the topic of ``infra/compose/portable/kafka.yml``.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import secrets
import subprocess
import sys
import traceback
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from neurosphere_adapters_kafka.publisher import KafkaPublisher
from neurosphere_api.app import create_app
from neurosphere_api.ingest import IngestSettings, hash_secret
from neurosphere_api.ingest import bootstrap as bootstrap_module
from neurosphere_api.ingest.bootstrap import configure_ingest_from_settings
from neurosphere_api.ingest.publisher_eventhubs import EventHubsPublisher
from neurosphere_core.cloud import Settings
from neurosphere_core.payload import CLOUDEVENT_TYPE_TELEMETRY
from neurosphere_core.platform.errors import PortUnavailableError

EVENTS = "/v1/ingest/events"
BROKER = "127.0.0.1:29092"
CANARY = "canary-9c1d-value"
OFF_AZURE = ["aws", "gcp", "kubernetes"]


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in sorted(os.environ):
        if name.startswith(("NS_KAFKA_", "NS_INGEST_")) or name == "NS_PLATFORM":
            monkeypatch.delenv(name, raising=False)


class FakeProducer:
    def __init__(self) -> None:
        self.closed = 0

    async def close(self) -> None:
        self.closed += 1


@pytest.fixture
def eventhubs(monkeypatch: pytest.MonkeyPatch) -> list[tuple[FakeProducer, dict[str, Any]]]:
    """Every Event Hubs client the bootstrap built, with its arguments."""
    built: list[tuple[FakeProducer, dict[str, Any]]] = []

    def create(settings: Settings, **kwargs: Any) -> FakeProducer:
        producer = FakeProducer()
        kwargs["lifetime"].register(producer)
        built.append((producer, {"settings": settings, **kwargs}))
        return producer

    monkeypatch.setattr(bootstrap_module, "create_eventhub_producer", create)
    return built


@pytest.fixture
def closed(monkeypatch: pytest.MonkeyPatch) -> list[KafkaPublisher]:
    """Every Kafka publisher that was closed (the real close still runs)."""
    seen: list[KafkaPublisher] = []
    original = KafkaPublisher.close

    async def close(self: KafkaPublisher) -> None:
        seen.append(self)
        await original(self)

    monkeypatch.setattr(KafkaPublisher, "close", close)
    return seen


def _producers(tmp_path: Path, secret: str) -> IngestSettings:
    path = tmp_path / "producers.json"
    doc = {
        "producers": [
            {
                "producer_id": "prod-platform",
                "secret_sha256": hash_secret(secret),
                "customer_id": "cust-platform",
                "cloud": "commercial",
                "sources": {"src-platform": "application"},
            }
        ]
    }
    path.write_text(json.dumps(doc), encoding="utf-8")
    return IngestSettings(producers_file=path)


def _configured(
    tmp_path: Path, platform: str, secret: str | None = None
) -> tuple[FastAPI, Settings]:
    settings = Settings(env="local", platform=platform)  # pyright: ignore[reportArgumentType]
    app = create_app(settings)
    conf = _producers(tmp_path, secret or secrets.token_urlsafe(16))
    assert configure_ingest_from_settings(app, settings, conf) is True
    return app, settings


def _publisher(app: FastAPI) -> object:
    return app.state.ingest_service._publisher


def test_azure_builds_event_hubs_with_the_same_arguments(
    tmp_path: Path, eventhubs: list[tuple[FakeProducer, dict[str, Any]]]
) -> None:
    app, settings = _configured(tmp_path, "azure")
    assert isinstance(_publisher(app), EventHubsPublisher)
    ((producer, call),) = eventhubs
    assert call == {
        "settings": settings,
        "lifetime": app.state.ingest_lifetime,
        "eventhub_name": "telemetry",
        "namespace": None,
    }
    with TestClient(app):
        assert producer.closed == 0
    assert producer.closed == 1


@pytest.mark.parametrize("platform", OFF_AZURE)
def test_off_azure_builds_the_kafka_publisher_and_closes_it(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    eventhubs: list[tuple[FakeProducer, dict[str, Any]]],
    closed: list[KafkaPublisher],
    platform: str,
) -> None:
    monkeypatch.setenv("NS_KAFKA_BOOTSTRAP_SERVERS", BROKER)
    app, _ = _configured(tmp_path, platform)
    publisher = _publisher(app)
    assert isinstance(publisher, KafkaPublisher)
    assert eventhubs == []
    with TestClient(app):
        assert closed == []
    assert closed == [publisher]


@pytest.mark.parametrize("platform", ["azure", "kubernetes"])
def test_publisher_is_closed_when_startup_fails(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    eventhubs: list[tuple[FakeProducer, dict[str, Any]]],
    closed: list[KafkaPublisher],
    platform: str,
) -> None:
    monkeypatch.setenv("NS_KAFKA_BOOTSTRAP_SERVERS", BROKER)
    settings = Settings(env="local", platform=platform)  # pyright: ignore[reportArgumentType]
    app = create_app(settings)

    @asynccontextmanager
    async def broken(_app: FastAPI) -> AsyncIterator[None]:
        if _app is app:
            raise RuntimeError("startup failed")
        yield

    app.router.lifespan_context = broken
    configure_ingest_from_settings(app, settings, _producers(tmp_path, "unused-value"))
    with pytest.raises(RuntimeError, match="startup failed"), TestClient(app):
        pass
    count = len(closed) + sum(producer.closed for producer, _ in eventhubs)
    assert count == 1


@pytest.mark.parametrize(
    ("env", "non_local", "reason"),
    [
        ({"NS_KAFKA_CLIENT_ID": CANARY}, False, "kafka_config"),
        ({"NS_KAFKA_BOOTSTRAP_SERVERS": f"user@{CANARY}"}, False, "kafka_config"),
        (
            {"NS_KAFKA_BOOTSTRAP_SERVERS": BROKER, "NS_KAFKA_SECURITY_PROTOCOL": CANARY},
            False,
            "kafka_config",
        ),
        (
            {"NS_KAFKA_BOOTSTRAP_SERVERS": f"{CANARY}:9092"},
            True,
            "workload_identity_unconfigured",
        ),
    ],
    ids=["missing_servers", "bad_servers", "bad_protocol", "non_local_without_auth"],
)
def test_bad_kafka_settings_fail_startup_without_echoing_a_value(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    eventhubs: list[tuple[FakeProducer, dict[str, Any]]],
    env: dict[str, str],
    non_local: bool,
    reason: str,
) -> None:
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    settings = Settings(
        env="dev" if non_local else "local",
        cloud="commercial",  # pyright: ignore[reportArgumentType]
        platform="kubernetes",  # pyright: ignore[reportArgumentType]
    )
    app = create_app(settings)
    conf = _producers(tmp_path, "unused-value")
    with caplog.at_level(logging.DEBUG), pytest.raises(PortUnavailableError) as raised:
        configure_ingest_from_settings(app, settings, conf)
    assert raised.value.reason == reason
    assert not hasattr(app.state, "ingest_service")
    assert eventhubs == []
    response = TestClient(app).post(
        EVENTS, headers={"content-type": "application/cloudevents+json"}, content=b"{}"
    )
    assert response.status_code == 503
    # What a startup crash would print, the captured logs and the response.
    printed = "".join(traceback.format_exception(raised.value))
    for text in (printed, caplog.text, response.text):
        assert CANARY not in text


_IMPORT_CHECK = """
import sys
from neurosphere_api import main  # the production import graph
from neurosphere_api.app import create_app
from neurosphere_api.ingest import IngestSettings, bootstrap
from neurosphere_api.ingest.bootstrap import configure_ingest_from_settings
from neurosphere_core.cloud import Settings

# No Event Hubs emulator or namespace here; only the import graph is under test.
bootstrap.create_eventhub_producer = lambda settings, **kwargs: object()
settings = Settings(env="local")
conf = IngestSettings(producers_file=sys.argv[1])
assert configure_ingest_from_settings(create_app(settings), settings, conf)
print(sorted(name for name in sys.modules if name.split(".")[0] == "aiokafka"))
"""


def test_the_azure_path_imports_no_kafka_client(tmp_path: Path) -> None:
    conf = _producers(tmp_path, "unused-value")
    done = subprocess.run(  # noqa: S603 - this interpreter and a constant script
        [sys.executable, "-c", _IMPORT_CHECK, str(conf.producers_file)],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip().splitlines()[-1] == "[]"


async def _broker_or_skip() -> None:
    try:
        async with asyncio.timeout(3):
            _reader, writer = await asyncio.open_connection("127.0.0.1", 29092)
    except (OSError, TimeoutError):
        if os.environ.get("NS_PORTABLE_KAFKA_REQUIRED") == "1":
            pytest.fail("the Kafka broker is required and not reachable")
        pytest.skip("no Kafka broker on 127.0.0.1:29092")
    else:
        writer.close()
        await writer.wait_closed()


@pytest.mark.portable
async def test_a_posted_event_is_read_from_the_topic(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from aiokafka import AIOKafkaConsumer

    await _broker_or_skip()
    topic = f"ns-test-ingest-{uuid.uuid4().hex}"
    monkeypatch.setenv("NS_KAFKA_BOOTSTRAP_SERVERS", BROKER)
    monkeypatch.setenv("NS_KAFKA_TOPIC", topic)
    secret = secrets.token_urlsafe(16)
    app, _ = _configured(tmp_path, "kubernetes", secret)
    event_id = f"evt-{uuid.uuid4().hex}"
    event = {
        "specversion": "1.0",
        "id": "ce-platform",
        "source": "synthetic/producer",
        "type": CLOUDEVENT_TYPE_TELEMETRY,
        "datacontenttype": "application/json",
        "data": {
            "schema_version": "1.0.0",
            "event_id": event_id,
            "event_time": "2026-01-01T00:00:00Z",
            "cloud": "commercial",
            "customer_id": "cust-platform",
            "source_id": "src-platform",
        },
    }
    headers = {
        "content-type": "application/cloudevents+json",
        "authorization": f"Bearer prod-platform.{secret}",
    }
    # The request runs on this loop, so the producer is started and closed on one loop.
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://edge") as client:
            response = await client.post(EVENTS, headers=headers, content=json.dumps(event))
    assert response.status_code == 202, response.text
    assert response.json()["accepted"] == 1

    consumer = AIOKafkaConsumer(
        topic, bootstrap_servers=BROKER, auto_offset_reset="earliest", group_id=None
    )
    async with asyncio.timeout(30):
        await consumer.start()
        try:
            message = await consumer.getone()
        finally:
            await consumer.stop()
    assert message.key == b"cust-platform|src-platform"
    assert message.value is not None
    assert event_id in message.value.decode("utf-8")
