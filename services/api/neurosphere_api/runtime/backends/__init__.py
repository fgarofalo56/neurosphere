"""Backend selection for the API composition (PRP-87 item 3).

``select_backends(settings, overrides)`` returns the ``Backends`` of the active ``NS_PLATFORM``:

* ``azure`` (the default): the Azure provider, built from static registrations. Entry points
  are NEVER loaded on this path, so a broken third-party adapter cannot affect an Azure
  deployment.
* any other target: that target's view of a fresh registry after ``load_entry_points()``, plus the
  vendor-neutral defaults of ``neutral`` over the ports the adapters registered. With no adapter
  package installed the view is empty and every ``ctx.port`` call reports
  ``platform_backend_missing``.

Builders reach it through ``BuildContext.backends`` and ``ctx.port(name, **options)``.
"""

from __future__ import annotations

from neurosphere_core.cloud import Settings
from neurosphere_core.platform import azure as core_azure
from neurosphere_core.platform.target import DeploymentTarget

from neurosphere_api.runtime.backends import azure as api_azure
from neurosphere_api.runtime.backends.azure import AzureRuntime
from neurosphere_api.runtime.backends.neutral import register_neutral_defaults
from neurosphere_api.runtime.backends.ports import ApiPortName
from neurosphere_api.runtime.backends.registry import (
    AnyPort,
    ApiBackendContext,
    ApiBackendRegistry,
    ApiBackends,
)
from neurosphere_api.runtime.overrides import CompositionOverrides

__all__ = [
    "AnyPort",
    "ApiBackendContext",
    "ApiBackendRegistry",
    "ApiBackends",
    "ApiPortName",
    "AzureRuntime",
    "select_backends",
]


def select_backends(
    settings: Settings, overrides: CompositionOverrides | None = None
) -> ApiBackends:
    """The ``Backends`` for ``settings.platform``; see the module docstring."""
    registry = ApiBackendRegistry()
    target = settings.platform
    if target is DeploymentTarget.AZURE:
        core_azure.register(registry)
        api_azure.register(registry)
        return ApiBackends(registry.for_target(target), AzureRuntime(overrides))
    registry.load_entry_points()
    register_neutral_defaults(registry, target)
    return ApiBackends(registry.for_target(target), None)
