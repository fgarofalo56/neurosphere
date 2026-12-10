"""PRP-87 item 3: ``select_backends`` and the port tables."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from neurosphere_api.runtime.backends import (
    ApiBackendRegistry,
    ApiPortName,
    select_backends,
)
from neurosphere_api.runtime.backends.azure import AZURE_API_FACTORIES
from neurosphere_core.cloud import CloudName, Settings
from neurosphere_core.platform import DeploymentTarget
from neurosphere_core.platform import registry as registry_module
from neurosphere_core.platform.azure.stores import AZURE_FACTORIES
from neurosphere_core.platform.registry import PortName


def _raise_if_called(*_args: Any, **_kwargs: Any) -> Any:
    raise AssertionError("entry_points() must not be called on the Azure path")


def test_azure_never_loads_entry_points(monkeypatch: pytest.MonkeyPatch) -> None:
    import importlib.metadata as metadata

    monkeypatch.setattr(registry_module, "entry_points", _raise_if_called)
    monkeypatch.setattr(metadata, "entry_points", _raise_if_called)
    for settings in (
        Settings(env="local"),
        Settings(env="local", platform=DeploymentTarget.AZURE),
        Settings(env="prod", cloud=CloudName.GOVERNMENT),
    ):
        backends = select_backends(settings)
        assert backends.target is DeploymentTarget.AZURE
        assert backends.azure is not None


def test_azure_supports_core_and_api_local_ports() -> None:
    backends = select_backends(Settings(env="local"))
    assert all(backends.supports(port) for port in AZURE_FACTORIES)
    assert all(backends.supports(port) for port in ApiPortName)
    assert not backends.supports(PortName.event_consumer)  # PRP-88


def test_api_port_values_never_collide_with_core_port_values() -> None:
    assert {p.value for p in ApiPortName}.isdisjoint({p.value for p in PortName})
    assert set(AZURE_API_FACTORIES) == set(ApiPortName)


def test_non_azure_target_is_empty_without_an_adapter(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    def no_entry_points(*, group: str) -> list[Any]:
        calls.append(group)
        return []

    monkeypatch.setattr(registry_module, "entry_points", no_entry_points)
    backends = select_backends(Settings(env="local", platform=DeploymentTarget.KUBERNETES))
    assert calls == ["neurosphere.backends"]
    assert backends.target is DeploymentTarget.KUBERNETES
    assert backends.azure is None
    assert not any(backends.supports(port) for port in (*PortName, *ApiPortName))


def test_non_azure_target_sees_what_an_entry_point_registers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def register(registry: ApiBackendRegistry) -> None:
        registry.register(DeploymentTarget.KUBERNETES, ApiPortName.job_store, lambda ctx: "job")
        registry.register(DeploymentTarget.KUBERNETES, PortName.audit_store, lambda ctx: "audit")

    entry = SimpleNamespace(name="fake", load=lambda: register)
    monkeypatch.setattr(registry_module, "entry_points", lambda *, group: [entry])
    backends = select_backends(Settings(env="local", platform=DeploymentTarget.KUBERNETES))
    assert backends.supports(ApiPortName.job_store)
    assert backends.supports(PortName.audit_store)
    assert not backends.supports(ApiPortName.report_store)


def test_a_broken_entry_point_fails_a_non_azure_selection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def boom() -> Any:
        raise ImportError("broken adapter")

    entry = SimpleNamespace(name="broken", load=boom)
    monkeypatch.setattr(registry_module, "entry_points", lambda *, group: [entry])
    with pytest.raises(RuntimeError, match="broken"):
        select_backends(Settings(env="local", platform=DeploymentTarget.AWS))
