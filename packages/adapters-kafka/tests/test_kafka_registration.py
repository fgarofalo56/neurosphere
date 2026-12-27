"""KafkaSettings, the local-only rules and the port registration."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any, Literal

import pytest
from aiokafka.abc import AbstractTokenProvider
from neurosphere_adapters_kafka.connection import connection_options
from neurosphere_adapters_kafka.consumer import KafkaEventConsumer
from neurosphere_adapters_kafka.publisher import KafkaPublisher
from neurosphere_adapters_kafka.registration import register
from neurosphere_adapters_kafka.settings import KafkaSettings, load_kafka_settings
from neurosphere_adapters_kafka.siem import KafkaSiemSink
from neurosphere_core.clients.lifetime import ClientLifetime
from neurosphere_core.cloud import Settings
from neurosphere_core.errors import InvalidSchemaError
from neurosphere_core.platform._names import DeploymentTarget
from neurosphere_core.platform.errors import PortUnavailableError
from neurosphere_core.platform.registry import BackendContext, BackendRegistry, PortName

EnvName = Literal["local", "dev", "test", "staging", "prod"]
PORTS = (PortName.event_publisher, PortName.event_consumer, PortName.siem_sink)


@dataclass(frozen=True)
class OptionsContext(BackendContext):
    options: Mapping[str, Any] = field(default_factory=dict[str, Any])


class Tokens(AbstractTokenProvider):
    async def token(self) -> str:  # pyright: ignore[reportIncompatibleMethodOverride]
        return "t"


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "BOOTSTRAP_SERVERS",
        "TOPIC",
        "GROUP_ID",
        "SIEM_TOPIC",
        "CLIENT_ID",
        "SECURITY_PROTOCOL",
        "ENVIRONMENT",
    ):
        monkeypatch.delenv("NS_KAFKA_" + name, raising=False)
    monkeypatch.setenv("NS_KAFKA_BOOTSTRAP_SERVERS", "127.0.0.1:29092")


def context(env: EnvName = "local", **options: Any) -> OptionsContext:
    settings = Settings(env=env, cloud=None if env == "local" else "commercial")  # pyright: ignore[reportArgumentType]
    return OptionsContext(
        settings=settings,
        platform_profile=settings.platform_profile,
        environ={},
        lifetime=ClientLifetime(),
        options=options,
    )


def build(port: PortName, ctx: BackendContext) -> Any:
    registry = BackendRegistry()
    register(registry)
    return registry.for_target(DeploymentTarget.AWS).create(port, ctx)


def test_defaults_and_local_plaintext() -> None:
    settings = load_kafka_settings("local")
    assert (settings.topic, settings.group_id, settings.security_protocol) == (
        "telemetry",
        None,
        "plaintext",
    )
    assert settings.siem_topic and settings.client_id


def test_outside_local_defaults_to_ssl_and_environment_cannot_be_overridden(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NS_KAFKA_ENVIRONMENT", "local")
    settings = load_kafka_settings("prod")
    assert settings.environment == "prod"
    assert settings.security_protocol == "ssl"


@pytest.mark.parametrize(
    ("variable", "value", "env"),
    [
        ("BOOTSTRAP_SERVERS", "kafka://user:pw-value@host:9092", "local"),
        ("TOPIC", "bad topic pw-value", "local"),
        ("SECURITY_PROTOCOL", "pw-value", "local"),
        ("SECURITY_PROTOCOL", "plaintext", "prod"),
    ],
)
def test_settings_errors_name_the_variable_and_never_the_value(
    monkeypatch: pytest.MonkeyPatch, variable: str, value: str, env: EnvName
) -> None:
    monkeypatch.setenv("NS_KAFKA_" + variable, value)
    with pytest.raises(InvalidSchemaError) as caught:
        load_kafka_settings(env)
    text = " ".join(issue.detail for issue in caught.value.errors or ())
    assert "NS_KAFKA_" + variable in text
    assert "pw-value" not in text


def test_bootstrap_servers_is_required(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NS_KAFKA_BOOTSTRAP_SERVERS")
    with pytest.raises(PortUnavailableError) as caught:
        build(PortName.event_publisher, context())
    assert caught.value.reason == "kafka_config"
    assert "NS_KAFKA_BOOTSTRAP_SERVERS" in str(caught.value)


@pytest.mark.parametrize("port", PORTS)
def test_every_port_is_refused_outside_local(port: PortName) -> None:
    with pytest.raises(PortUnavailableError) as caught:
        build(port, context("prod"))
    assert caught.value.reason == "kafka_auth_unconfigured"
    assert "127.0.0.1" not in str(caught.value)


@pytest.mark.parametrize("cls", [KafkaPublisher, KafkaEventConsumer, KafkaSiemSink])
def test_a_token_provider_allows_a_non_local_start(cls: type) -> None:
    cls(load_kafka_settings("prod"), token_provider=Tokens())


def test_transport_options() -> None:
    provider = Tokens()
    secured = connection_options(load_kafka_settings("prod"), provider)
    assert secured["security_protocol"] == "SASL_SSL"
    assert secured["sasl_mechanism"] == "OAUTHBEARER"
    assert secured["sasl_oauth_token_provider"] is provider
    assert secured["ssl_context"].check_hostname
    local = connection_options(load_kafka_settings("local"), None)
    assert local["security_protocol"] == "PLAINTEXT"
    assert "ssl_context" not in local


def test_local_ssl_without_a_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NS_KAFKA_SECURITY_PROTOCOL", "ssl")
    options = connection_options(load_kafka_settings("local"), None)
    assert options["security_protocol"] == "SSL"


@pytest.mark.parametrize(
    "target", [DeploymentTarget.AWS, DeploymentTarget.GCP, DeploymentTarget.KUBERNETES]
)
def test_factories_build_outside_a_loop(target: DeploymentTarget) -> None:
    registry = BackendRegistry()
    register(registry)
    backends = registry.for_target(target)
    ctx = context()
    assert isinstance(backends.create(PortName.event_publisher, ctx), KafkaPublisher)
    assert isinstance(backends.create(PortName.event_consumer, ctx), KafkaEventConsumer)
    assert isinstance(backends.create(PortName.siem_sink, ctx), KafkaSiemSink)


def test_azure_gets_nothing() -> None:
    registry = BackendRegistry()
    register(registry)
    backends = registry.for_target(DeploymentTarget.AZURE)
    assert not any(backends.supports(port) for port in PORTS)


@pytest.mark.parametrize("port", PORTS)
def test_unknown_option_is_a_type_error(port: PortName) -> None:
    with pytest.raises(TypeError, match="unknown option"):
        build(port, context(producer=object()))


@pytest.mark.parametrize("port", PORTS)
async def test_clients_are_closed_with_the_lifetime(
    port: PortName, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = context()
    closed: list[object] = []
    built = {
        PortName.event_publisher: KafkaPublisher,
        PortName.event_consumer: KafkaEventConsumer,
        PortName.siem_sink: KafkaSiemSink,
    }[port]

    async def close(self: object) -> None:
        closed.append(self)

    monkeypatch.setattr(built, "close", close)
    client = build(port, ctx)
    assert ctx.lifetime is not None
    await ctx.lifetime.aclose()
    assert closed == [client]


@pytest.mark.parametrize(
    ("variable", "ingestion", "expected"),
    [
        (None, SimpleNamespace(consumer_group="from-worker"), "from-worker"),
        ("from-env", SimpleNamespace(consumer_group="from-worker"), "from-env"),
        (None, None, "normalizer"),
    ],
)
def test_consumer_group_precedence(
    monkeypatch: pytest.MonkeyPatch, variable: str | None, ingestion: object, expected: str
) -> None:
    if variable:
        monkeypatch.setenv("NS_KAFKA_GROUP_ID", variable)
    consumer = build(PortName.event_consumer, context(ingestion=ingestion))
    assert consumer._group_id == expected


def test_plaintext_cannot_be_built_outside_local() -> None:
    with pytest.raises(ValueError, match="NS_ENV is local"):
        KafkaSettings(environment="prod", bootstrap_servers="b:9092", security_protocol="plaintext")
