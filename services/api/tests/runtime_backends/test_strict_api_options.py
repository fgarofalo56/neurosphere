"""PRP-87 item 4: strict API-local port options, and the two port-name families stay disjoint."""

from __future__ import annotations

from types import MappingProxyType
from typing import Any

import pytest
from neurosphere_api.runtime.backends import ApiPortName
from neurosphere_api.runtime.backends.azure import AZURE_API_FACTORIES
from neurosphere_core.cloud import CloudName, Settings
from neurosphere_core.platform import DeploymentTarget, platform_profile_for
from neurosphere_core.platform.azure import AzureBackendContext
from neurosphere_core.platform.registry import PortName


def _untouched() -> Any:
    raise AssertionError("an option check must run before any client is touched")


def _context(**options: Any) -> AzureBackendContext:
    return AzureBackendContext(
        settings=Settings(env="local", cloud=CloudName.COMMERCIAL),
        platform_profile=platform_profile_for(DeploymentTarget.AZURE, CloudName.COMMERCIAL),
        environ={},
        options=MappingProxyType(options),
        cosmos_client=_untouched,
        database_name=_untouched,
    )


def test_core_and_api_port_names_are_disjoint() -> None:
    assert {port.value for port in PortName}.isdisjoint({port.value for port in ApiPortName})


def test_every_api_port_has_an_azure_factory() -> None:
    assert set(AZURE_API_FACTORIES) == set(ApiPortName)


@pytest.mark.parametrize("port", sorted(AZURE_API_FACTORIES, key=str), ids=str)
def test_a_misspelt_option_is_refused_by_name(port: ApiPortName) -> None:
    with pytest.raises(TypeError, match="contaner"):
        AZURE_API_FACTORIES[port](_context(contaner="elsewhere"))
