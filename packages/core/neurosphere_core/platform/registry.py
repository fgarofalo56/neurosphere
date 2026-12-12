"""Backend registry: maps (deployment target, port) to a factory. Import-light, no vendor SDK."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from importlib.metadata import entry_points
from typing import TYPE_CHECKING, Protocol, runtime_checkable

from neurosphere_core.cloud.settings import Settings
from neurosphere_core.platform._names import DeploymentTarget
from neurosphere_core.platform.errors import PortUnavailableError
from neurosphere_core.platform.target import PlatformProfile

if TYPE_CHECKING:
    # Type-only: ``neurosphere_core.clients`` imports Azure SDK clients at package import.
    from neurosphere_core.clients.lifetime import ClientLifetime

__all__ = [
    "ENTRY_POINT_GROUP",
    "BackendContext",
    "BackendFactory",
    "BackendRegistry",
    "Backends",
    "PortName",
]

ENTRY_POINT_GROUP = "neurosphere.backends"


class PortName(StrEnum):
    catalog_backend = "catalog_backend"
    catalog_repository = "catalog_repository"
    graph_query = "graph_query"
    review_queue = "review_queue"
    policy_store = "policy_store"
    policy_admin_store = "policy_admin_store"
    revocation_store = "revocation_store"
    revocation_reader = "revocation_reader"
    audit_store = "audit_store"
    intent_store = "intent_store"
    execution_control = "execution_control"
    hitl_store = "hitl_store"
    decision_store = "decision_store"
    ledger_store = "ledger_store"
    ledger_reader = "ledger_reader"
    aggregate_store = "aggregate_store"
    recommendation_store = "recommendation_store"
    evaluation_store = "evaluation_store"
    price_snapshot_store = "price_snapshot_store"
    admin_config_store = "admin_config_store"
    mcp_server_store = "mcp_server_store"
    register_store = "register_store"
    gateway_store = "gateway_store"
    event_publisher = "event_publisher"
    event_consumer = "event_consumer"
    object_store = "object_store"
    search = "search"
    index_sink = "index_sink"
    token_provider = "token_provider"  # noqa: S105 - a port name, not a credential
    secret_reader = "secret_reader"  # noqa: S105 - a port name, not a credential
    model_adapter = "model_adapter"
    judge = "judge"
    telemetry_exporter = "telemetry_exporter"
    siem_sink = "siem_sink"
    analytics = "analytics"


@dataclass(frozen=True)
class BackendContext:
    settings: Settings
    platform_profile: PlatformProfile
    environ: Mapping[str, str]
    lifetime: ClientLifetime | None = None


BackendFactory = Callable[[BackendContext], object]


@runtime_checkable
class Backends(Protocol):
    @property
    def target(self) -> DeploymentTarget: ...

    def supports(self, port: PortName) -> bool: ...

    def create(self, port: PortName, ctx: BackendContext) -> object:
        """Build the port; raises ``PortUnavailableError("platform_backend_missing")``."""
        ...


class _TargetBackends:
    def __init__(
        self, target: DeploymentTarget, factories: Mapping[PortName, BackendFactory]
    ) -> None:
        self._target = target
        self._factories = factories

    @property
    def target(self) -> DeploymentTarget:
        return self._target

    def supports(self, port: PortName) -> bool:
        return port in self._factories

    def create(self, port: PortName, ctx: BackendContext) -> object:
        factory = self._factories.get(port)
        if factory is None:
            raise PortUnavailableError(
                "platform_backend_missing",
                f"no backend registered for port {port.value} on {self._target.value}",
            )
        return factory(ctx)


class BackendRegistry:
    def __init__(self) -> None:
        self._factories: dict[DeploymentTarget, dict[PortName, BackendFactory]] = {}

    def register(self, target: DeploymentTarget, port: PortName, factory: BackendFactory) -> None:
        bucket = self._factories.setdefault(target, {})
        if port in bucket:
            raise ValueError(f"backend already registered for {target.value}/{port.value}")
        bucket[port] = factory

    def for_target(self, target: DeploymentTarget) -> Backends:
        # A live view: later registrations are visible to a Backends already handed out.
        return _TargetBackends(target, self._factories.setdefault(target, {}))

    def load_entry_points(self, group: str = ENTRY_POINT_GROUP) -> None:
        """Load each entry point as ``register(registry) -> None`` and call it; errors propagate."""
        for entry in entry_points(group=group):
            try:
                register = entry.load()
                register(self)
            except Exception as exc:
                raise RuntimeError(f"backend entry point {entry.name!r} failed: {exc}") from exc
