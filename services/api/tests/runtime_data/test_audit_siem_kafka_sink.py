"""PRP-92 item 6: ``NS_AUDIT_SIEM_SINK=kafka`` through the real data builder.

Selection, failure reporting and shutdown need no broker. The ``portable`` test sends one audit
record through the real exporter to the broker of ``infra/compose/portable/kafka.yml``.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import pytest
from authz.authz_helpers import FakeClock  # pyright: ignore[reportMissingImports]
from fastapi import FastAPI
from fastapi.testclient import TestClient
from neurosphere_adapters_kafka.siem import KafkaSiemSink
from neurosphere_api.app import create_app
from neurosphere_api.runtime import compose_app
from neurosphere_api.runtime.backends.table import ApiBackendRegistry
from neurosphere_contracts.scope.v1.identity_scope import IdentityScope as ContractScope
from neurosphere_core.audit import (
    AuditContext,
    AuditRepository,
    InMemoryAuditStore,
    build_before,
    make_subject,
)
from neurosphere_core.cloud import Settings
from neurosphere_core.platform.registry import PortName
from neurosphere_core.platform.target import DeploymentTarget
from neurosphere_core.scope import IdentityScope
from runtime_api.runtime_helpers import (  # pyright: ignore[reportMissingImports]
    configure_auth_env,
)

from .data_helpers import builders_with_real_data, data_overrides

CHAIN = "contoso.domain-retail"
BROKER = "127.0.0.1:29092"
CANARY = "canary-7f3a-value"
OFF_AZURE = ["aws", "gcp", "kubernetes"]


@pytest.fixture(autouse=True)
def _clean_sink_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in sorted(os.environ):
        if name.startswith(("NS_KAFKA_", "NS_AUDIT_SIEM_")) or name == "NS_PLATFORM":
            monkeypatch.delenv(name, raising=False)


@pytest.fixture
def closed(monkeypatch: pytest.MonkeyPatch) -> list[KafkaSiemSink]:
    """Every sink that was closed (the real close still runs)."""
    seen: list[KafkaSiemSink] = []
    original = KafkaSiemSink.close

    async def close(self: KafkaSiemSink) -> None:
        seen.append(self)
        await original(self)

    monkeypatch.setattr(KafkaSiemSink, "close", close)
    return seen


def _app(
    monkeypatch: pytest.MonkeyPatch, platform: str, env: dict[str, str], *, fail: bool = False
) -> tuple[FastAPI, Any]:
    """The composed app with the real data builder; ``fail`` breaks the inner startup."""
    configure_auth_env(monkeypatch)
    monkeypatch.setenv("NS_PLATFORM", platform)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    settings = Settings()
    app = create_app(settings)
    if fail:

        @asynccontextmanager
        async def broken(_app: FastAPI) -> AsyncIterator[None]:
            if _app is app:
                raise RuntimeError("startup failed")
            yield

        app.router.lifespan_context = broken
    registry = compose_app(
        app,
        settings,
        data_overrides(FakeClock(), without=("audit",)),
        builders=builders_with_real_data(),
        env_probes=(),
    )
    return app, registry


def _kafka_env(**extra: str) -> dict[str, str]:
    return {
        "NS_AUDIT_SIEM_SINK": "kafka",
        "NS_KAFKA_BOOTSTRAP_SERVERS": BROKER,
        **extra,
    }


def _health(app: FastAPI) -> tuple[str, str, str | None]:
    snap = app.state.siem_sink_health.snapshot()
    return snap.sink, snap.state, snap.reason


@pytest.mark.parametrize("platform", OFF_AZURE)
def test_off_azure_composes_the_kafka_sink_and_closes_it(
    monkeypatch: pytest.MonkeyPatch, closed: list[KafkaSiemSink], platform: str
) -> None:
    app, registry = _app(monkeypatch, platform, _kafka_env())
    assert registry.get("audit_siem").state == "ok"
    assert _health(app) == ("kafka", "ok", None)
    with TestClient(app):
        assert closed == []
    assert len(closed) == 1


def test_sink_is_closed_when_startup_fails(
    monkeypatch: pytest.MonkeyPatch, closed: list[KafkaSiemSink]
) -> None:
    app, registry = _app(monkeypatch, "kubernetes", _kafka_env(), fail=True)
    assert registry.get("audit_siem").state == "ok"
    with pytest.raises(RuntimeError, match="startup failed"), TestClient(app):
        pass
    assert len(closed) == 1


def _non_local(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NS_ENV", "dev")
    monkeypatch.setenv("NS_CLOUD", "commercial")
    # Overrides are refused outside local; this test injects them on purpose.
    monkeypatch.setattr(
        "neurosphere_api.runtime.compose.refuse_overrides_outside_local", lambda *_: None
    )


@pytest.mark.parametrize(
    ("platform", "env", "non_local"),
    [
        ("azure", _kafka_env(NS_KAFKA_CLIENT_ID=CANARY), False),
        ("kubernetes", {"NS_AUDIT_SIEM_SINK": "kafka", "NS_KAFKA_CLIENT_ID": CANARY}, False),
        ("kubernetes", _kafka_env(NS_KAFKA_BOOTSTRAP_SERVERS=f"user@{CANARY}"), False),
        ("aws", _kafka_env(NS_KAFKA_SECURITY_PROTOCOL=CANARY), False),
        ("gcp", _kafka_env(NS_KAFKA_SIEM_TOPIC=f"{CANARY} !"), False),
        # Outside local there is no token provider until PRP-94.
        ("kubernetes", _kafka_env(NS_KAFKA_BOOTSTRAP_SERVERS=f"{CANARY}:9092"), True),
        (
            "kubernetes",
            _kafka_env(NS_KAFKA_SECURITY_PROTOCOL="plaintext", NS_KAFKA_CLIENT_ID=CANARY),
            True,
        ),
        (
            "kubernetes",
            {"NS_AUDIT_SIEM_SINK": "eventhubs", "NS_AUDIT_SIEM_EVENTHUBS_NAME": CANARY},
            False,
        ),
    ],
    ids=[
        "kafka_on_azure",
        "no_bootstrap_servers",
        "bad_bootstrap_servers",
        "bad_protocol",
        "bad_topic",
        "non_local_without_auth",
        "non_local_plaintext",
        "eventhubs_off_azure",
    ],
)
def test_a_sink_that_cannot_be_built_fails_only_audit_siem(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    closed: list[KafkaSiemSink],
    platform: str,
    env: dict[str, str],
    non_local: bool,
) -> None:
    if non_local:
        _non_local(monkeypatch)
    monkeypatch.setattr(
        ApiBackendRegistry, "load_entry_points", _registry_with_memory_audit(InMemoryAuditStore())
    )
    with caplog.at_level(logging.DEBUG):
        app, registry = _app(monkeypatch, platform, env)
        with TestClient(app) as client:
            ready = client.get("/readyz").text
    status = registry.get("audit_siem")
    assert (status.state, status.reason) == ("failed", "audit_siem_settings_invalid")
    sink = env["NS_AUDIT_SIEM_SINK"]
    assert _health(app) == (sink, "failed", "audit_siem_settings_invalid")
    if platform != "azure":  # azure composes its audit store from Cosmos, absent here
        assert registry.get("audit").state == "ok"
    snapshot = repr(app.state.siem_sink_health.snapshot())
    for text in (caplog.text, ready, snapshot):
        assert CANARY not in text
    assert closed == []


def _registry_with_memory_audit(store: InMemoryAuditStore) -> Any:
    """Load only the Kafka package, plus an in-memory audit store in place of PostgreSQL."""

    def load(registry: ApiBackendRegistry, group: str = "") -> None:
        from neurosphere_adapters_kafka.registration import register

        register(registry)
        for target in OFF_AZURE:
            port = PortName.audit_store
            registry.register(DeploymentTarget(target), port, lambda _ctx: store)

    return load


def _audit_context() -> AuditContext:
    contract = ContractScope.model_validate(
        {
            "schema_version": "1.0.0",
            "cloud": "commercial",
            "customer_id": "contoso",
            "principal": {
                "principal_id": "commercial:contoso:entra:person:psn_0123456789abcdef",
                "principal_pseudonym": "p-7f3a9c21",
                "principal_kind": "user",
            },
            "roles": [],
            "allowed_domains": ["commercial:contoso:catalog:domain:retail"],
            "allowed_resources": [],
            "policy_version": "v1",
            "derived_at": "2026-10-10T00:00:00Z",
            "scope_hash": "sha256:" + "0" * 64,
        }
    )
    scope = IdentityScope._from_verified_contract(contract)  # pyright: ignore[reportPrivateUsage]
    return AuditContext.from_scope(
        scope, correlation_id="corr-7c41e2", operation="action.execute", channel="rest"
    )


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
async def test_an_audit_record_reaches_the_topic_once_and_redacted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from aiokafka import AIOKafkaConsumer

    await _broker_or_skip()
    topic = f"ns-test-siem-{uuid.uuid4().hex}"
    monkeypatch.setattr(
        ApiBackendRegistry, "load_entry_points", _registry_with_memory_audit(InMemoryAuditStore())
    )
    app, registry = _app(monkeypatch, "kubernetes", _kafka_env(NS_KAFKA_SIEM_TOPIC=topic))
    assert registry.get("audit_siem").state == "ok"
    repository = app.state.audit_repository
    assert isinstance(repository, AuditRepository)
    # A GUID-shaped ETag stays in the durable record and is scrubbed from the export.
    etag = str(uuid.uuid4())
    subject = make_subject(
        "commercial:contoso:foundry:model_deployment:eastus2/chat-prod",
        "model_deployment",
        target_version=f'"{etag}"',
    )
    async with app.router.lifespan_context(app):
        record = await repository.append(CHAIN, build_before(_audit_context(), subject))
        assert app.state.siem_sink_health.snapshot().total_sent == 1

    consumer = AIOKafkaConsumer(
        topic, bootstrap_servers=BROKER, auto_offset_reset="earliest", group_id=None
    )
    async with asyncio.timeout(30):
        await consumer.start()
        try:
            message = await consumer.getone()
            more = await consumer.getmany(timeout_ms=500)
        finally:
            await consumer.stop()
    assert not any(more.values())
    assert message.value is not None
    body = message.value.decode("ascii")
    event = json.loads(body)
    assert event["event_type"] == "neurosphere.audit.v1"
    assert event["record"]["audit_id"] == record.audit_id.root
    assert etag not in body
