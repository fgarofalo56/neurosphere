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

from neurosphere_core.platform._names import DeploymentTarget
from neurosphere_core.platform.azure.context import AzureBackendContext
from neurosphere_core.platform.azure.stores import AZURE_FACTORIES
from neurosphere_core.platform.registry import BackendRegistry

__all__ = ["AzureBackendContext", "register"]


def register(registry: BackendRegistry) -> None:
    """Register the Azure factories for the core ports the API builds today."""
    for port, factory in AZURE_FACTORIES.items():
        registry.register(DeploymentTarget.AZURE, port, factory)
