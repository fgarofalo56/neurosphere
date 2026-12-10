"""PRP-87 item 4: an unknown option never selects a default (every core Azure factory is strict)."""

from __future__ import annotations

from types import MappingProxyType
from typing import Any

import pytest
from neurosphere_core.cloud import CloudName, Settings
from neurosphere_core.platform import DeploymentTarget, platform_profile_for
from neurosphere_core.platform.azure import AzureBackendContext
from neurosphere_core.platform.azure.stores import AZURE_FACTORIES, check_options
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


@pytest.mark.parametrize("port", sorted(AZURE_FACTORIES, key=str), ids=str)
def test_a_misspelt_option_is_refused_by_name(port: PortName) -> None:
    with pytest.raises(TypeError, match="contaner"):
        AZURE_FACTORIES[port](_context(contaner="elsewhere"))


def test_check_options_accepts_the_allowed_keys_and_names_the_rest() -> None:
    check_options({"container": "c"}, ("container", "tail_container"), "audit_store")
    with pytest.raises(TypeError, match="'bogus' for audit_store"):
        check_options({"container": "c", "bogus": 1}, ("container",), "audit_store")
