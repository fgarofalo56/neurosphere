"""PRP-89 item 6: the ``platform_startup`` registry key and the ``PlatformStartup`` Protocol."""

from __future__ import annotations

import subprocess
import sys

import pytest
from neurosphere_core.platform._names import DeploymentTarget
from neurosphere_core.platform.registry import BackendRegistry, PortName
from neurosphere_core.platform.startup import PLATFORM_STARTUP, PlatformStartup


class _Step:
    step = "fake"

    async def prepare(self) -> None:
        return None


def test_the_key_is_not_a_port_name() -> None:
    assert PLATFORM_STARTUP == "platform_startup"
    assert "platform_startup" not in {port.value for port in PortName}


def test_the_registry_keys_on_the_string_value() -> None:
    registry = BackendRegistry()
    registry.register(DeploymentTarget.GCP, PLATFORM_STARTUP, lambda ctx: _Step())
    assert registry.for_target(DeploymentTarget.GCP).supports(PLATFORM_STARTUP)
    assert not registry.for_target(DeploymentTarget.AWS).supports(PLATFORM_STARTUP)
    with pytest.raises(ValueError, match="gcp/platform_startup"):
        registry.register(DeploymentTarget.GCP, PLATFORM_STARTUP, lambda ctx: _Step())


def test_the_protocol_needs_a_step_and_prepare() -> None:
    assert isinstance(_Step(), PlatformStartup)
    assert not isinstance(object(), PlatformStartup)


def test_import_loads_no_vendor_sdk() -> None:
    code = (
        "import sys, neurosphere_core.platform.startup;"
        "bad = sorted(m for m in sys.modules if m.split('.')[0] in {'asyncpg', 'boto3'}"
        " or m.startswith(('azure.cosmos', 'azure.identity', 'google.cloud')));"
        "print(bad[:5]); raise SystemExit(1 if bad else 0)"
    )
    result = subprocess.run(  # noqa: S603 - fixed argv, no untrusted input
        [sys.executable, "-c", code], capture_output=True, text=True
    )
    assert result.returncode == 0, result.stdout + result.stderr
