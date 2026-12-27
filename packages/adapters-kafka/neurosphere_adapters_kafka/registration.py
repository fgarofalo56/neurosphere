"""Entry-point registration for the kafka adapters.

``register`` serves every target that has no Event Hubs. Nothing here, and nothing ``register``
calls, imports ``aiokafka``; each factory imports its adapter when a port is built. No token
provider is passed (PRP-94 supplies one), so a start outside ``NS_ENV=local`` is refused.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from typing import TYPE_CHECKING, Any

from neurosphere_core.errors import InvalidSchemaError
from neurosphere_core.platform._names import DeploymentTarget
from neurosphere_core.platform.errors import PortUnavailableError
from neurosphere_core.platform.registry import BackendContext, PortName

if TYPE_CHECKING:
    from neurosphere_core.clients.lifetime import ClientLifetime
    from neurosphere_core.platform.registry import BackendRegistry

    from neurosphere_adapters_kafka.settings import KafkaSettings

__all__ = ["register"]

_TARGETS = (DeploymentTarget.AWS, DeploymentTarget.GCP, DeploymentTarget.KUBERNETES)


def _options(ctx: BackendContext, allowed: Collection[str], what: str) -> Mapping[str, Any]:
    """The call's options; a key outside ``allowed`` raises ``TypeError``."""
    options: Mapping[str, Any] = getattr(ctx, "options", {})
    for key in sorted(options):
        if key not in allowed:
            raise TypeError(f"unknown option {key!r} for {what}; allowed: {sorted(allowed)}")
    return options


def _lifetime(ctx: BackendContext) -> ClientLifetime:
    if ctx.lifetime is None:
        raise TypeError("a Kafka port needs a ClientLifetime to close it")
    return ctx.lifetime


def _settings(ctx: BackendContext) -> KafkaSettings:
    from neurosphere_adapters_kafka.settings import load_kafka_settings

    try:
        return load_kafka_settings(ctx.settings.env)
    except InvalidSchemaError as exc:
        # Variable names and rules only; the loader never repeats a value.
        issues = "; ".join(issue.detail for issue in exc.errors or ())
        raise PortUnavailableError(
            "kafka_config", f"the Kafka settings are invalid ({issues})"
        ) from None


def _event_publisher(ctx: BackendContext) -> object:
    _options(ctx, (), "event_publisher")
    lifetime = _lifetime(ctx)
    from neurosphere_adapters_kafka.publisher import KafkaPublisher

    return lifetime.register(KafkaPublisher(_settings(ctx)))


def _event_consumer(ctx: BackendContext) -> object:
    options = _options(ctx, ("ingestion",), "event_consumer")
    lifetime = _lifetime(ctx)
    from neurosphere_adapters_kafka.consumer import KafkaEventConsumer

    settings = _settings(ctx)
    # NS_KAFKA_GROUP_ID wins; otherwise the group the ingestion worker is configured with.
    group = settings.group_id or getattr(options.get("ingestion"), "consumer_group", None)
    return lifetime.register(KafkaEventConsumer(settings, group_id=group))


def _siem_sink(ctx: BackendContext) -> object:
    _options(ctx, (), "siem_sink")
    lifetime = _lifetime(ctx)
    from neurosphere_adapters_kafka.siem import KafkaSiemSink

    return lifetime.register(KafkaSiemSink(_settings(ctx)))


def register(registry: BackendRegistry) -> None:
    """Register the Kafka backends of every target but Azure."""
    for target in _TARGETS:
        registry.register(target, PortName.event_publisher, _event_publisher)
        registry.register(target, PortName.event_consumer, _event_consumer)
        registry.register(target, PortName.siem_sink, _siem_sink)
