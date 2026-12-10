"""The API's view of the backend registry: core and API-local ports behind one ``create``.

``ApiBackendRegistry`` is the core ``BackendRegistry`` with ``register`` widened to accept an
:class:`ApiPortName`; the registry keys on the string value, so both enums share one table and an
adapter package may register either family. ``ApiBackends`` satisfies the core ``Backends``
Protocol (its ``port`` parameters are wider) and carries the Azure runtime, when there is one.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, cast

from neurosphere_core.platform.registry import (
    BackendContext,
    BackendFactory,
    BackendRegistry,
    Backends,
    PortName,
)
from neurosphere_core.platform.target import DeploymentTarget

from neurosphere_api.runtime.backends.ports import ApiPortName

if TYPE_CHECKING:
    from neurosphere_api.runtime.backends.azure import AzureRuntime

__all__ = ["AnyPort", "ApiBackendContext", "ApiBackendRegistry", "ApiBackends"]

AnyPort = PortName | ApiPortName


def _no_options() -> Mapping[str, Any]:
    return MappingProxyType({})


@dataclass(frozen=True, kw_only=True)
class ApiBackendContext(BackendContext):
    """``BackendContext`` plus per-call ``options`` for a non-Azure target (no Cosmos accessors)."""

    options: Mapping[str, Any] = field(default_factory=_no_options)


class ApiBackendRegistry(BackendRegistry):
    def register(  # type: ignore[override]  # widened: ApiPortName shares the registry key space
        self, target: DeploymentTarget, port: AnyPort, factory: BackendFactory
    ) -> None:
        super().register(target, cast(PortName, port), factory)


class ApiBackends:
    """The active platform's core ``Backends`` view plus the Azure runtime (``None`` off Azure)."""

    def __init__(self, view: Backends, azure: AzureRuntime | None = None) -> None:
        self._view = view
        self._azure = azure

    @property
    def target(self) -> DeploymentTarget:
        return self._view.target

    @property
    def azure(self) -> AzureRuntime | None:
        """The Azure provider's shared state (Cosmos client); ``None`` off Azure."""
        return self._azure

    def supports(self, port: AnyPort) -> bool:
        return self._view.supports(cast(PortName, port))

    def create(self, port: AnyPort, ctx: BackendContext) -> object:
        """Build the port; raises ``PortUnavailableError("platform_backend_missing")``."""
        return self._view.create(cast(PortName, port), ctx)
