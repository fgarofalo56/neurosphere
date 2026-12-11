"""``ApiBackendRegistry``: the core registry widened to accept API-local port names.

A leaf module (it imports neither ``registry`` nor ``azure``) so both can share it without an
import cycle. It is re-exported from ``neurosphere_api.runtime.backends.registry``.
"""

from __future__ import annotations

from typing import cast

from neurosphere_core.platform.registry import BackendFactory, BackendRegistry, PortName
from neurosphere_core.platform.target import DeploymentTarget

from neurosphere_api.runtime.backends.ports import ApiPortName

__all__ = ["ApiBackendRegistry"]


class ApiBackendRegistry(BackendRegistry):
    def register(  # type: ignore[override]  # widened: ApiPortName shares the registry key space
        self, target: DeploymentTarget, port: PortName | ApiPortName, factory: BackendFactory
    ) -> None:
        super().register(target, cast(PortName, port), factory)
