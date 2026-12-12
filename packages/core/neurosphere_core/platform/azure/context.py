"""The Azure backend context (PRP-87 item 3): a leaf module so factories and registration share it.

``AzureBackendContext`` is a ``BackendContext`` plus the per-call ``options`` (the arguments a
builder passes today, such as a container name taken from a settings object) and accessors for
the shared Cosmos client that the API's Azure provider owns. It is re-exported from
``neurosphere_core.platform.azure.registration`` and ``neurosphere_core.platform.azure``.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any

from neurosphere_core.platform.registry import BackendContext

__all__ = ["AzureBackendContext"]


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
