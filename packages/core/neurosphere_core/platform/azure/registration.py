"""Azure registration of the core ports (PRP-87 item 3).

``register(registry)`` fills ``BackendRegistry`` for ``DeploymentTarget.AZURE`` with factories
that wrap today's constructors exactly: same class, same arguments, same container name. The
factories take an :class:`AzureBackendContext`: a ``BackendContext`` plus the per-call
``options`` (the arguments a builder passes today, such as a container name taken from a
settings object) and accessors for the shared Cosmos client that the API's Azure provider owns.

Only ports whose stores the API builds today are registered. The event-stream and object-store
families belong to PRP-88 and are not registered here; the port Protocols are not imported at
registration time (each factory imports its Azure class on first use).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any

from neurosphere_core.platform._names import DeploymentTarget
from neurosphere_core.platform.azure.stores import AZURE_FACTORIES
from neurosphere_core.platform.registry import BackendContext, BackendRegistry

__all__ = ["AzureBackendContext", "register"]


def _no_options() -> Mapping[str, Any]:
    return MappingProxyType({})


@dataclass(frozen=True, kw_only=True)
class AzureBackendContext(BackendContext):
    """What an Azure factory needs beyond ``BackendContext``; built per ``ctx.port`` call."""

    #: Constructor arguments the caller passes today (container names, retention, cloud...).
    options: Mapping[str, Any] = field(default_factory=_no_options)
    #: The shared aio Cosmos client. Raises the composition's unavailable error when absent.
    cosmos_client: Callable[[], Any]
    #: The ``NS_STORE_DATABASE`` name. Evaluated after ``cosmos_client`` where a builder does.
    database_name: Callable[[], str]

    def database(self) -> Any:
        """``NS_STORE_DATABASE`` on the shared client (the client is resolved first)."""
        return self.cosmos_client().get_database_client(self.database_name())


def register(registry: BackendRegistry) -> None:
    """Register the Azure factories for the core ports the API builds today."""
    for port, factory in AZURE_FACTORIES.items():
        registry.register(DeploymentTarget.AZURE, port, factory)
