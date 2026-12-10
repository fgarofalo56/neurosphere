"""PRP-87 item 3: ``BuildContext.port`` / ``backends`` over a hand-made ``CompositionState``."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from neurosphere_api.runtime import CompositionOverrides
from neurosphere_api.runtime.backends import ApiBackendRegistry, ApiPortName
from neurosphere_api.runtime.builders import (
    BuildContext,
    BuilderSpec,
    ComponentUnavailableError,
    CompositionState,
)
from neurosphere_api.runtime.status import ComponentRegistry
from neurosphere_core.clients import ClientLifetime
from neurosphere_core.cloud import CloudName, Settings
from neurosphere_core.platform import DeploymentTarget
from neurosphere_core.platform import registry as registry_module
from neurosphere_core.platform.registry import PortName


class FakeContainer:
    def __init__(self, name: str) -> None:
        self.name = name


class FakeDatabase:
    def __init__(self, name: str) -> None:
        self.name = name

    def get_container_client(self, name: str) -> FakeContainer:
        return FakeContainer(name)


class FakeClient:
    def get_database_client(self, name: str) -> FakeDatabase:
        return FakeDatabase(name)


def _context(
    settings: Settings | None = None,
    overrides: CompositionOverrides | None = None,
    *,
    cosmos_factory: Any = None,
) -> tuple[CompositionState, BuildContext]:
    state = CompositionState(
        app=FastAPI(),
        settings=settings or Settings(env="local", cloud=CloudName.COMMERCIAL),
        overrides=overrides or CompositionOverrides(),
        registry=ComponentRegistry(),
        environ={},
        lifetime=ClientLifetime(),
    )
    state.cosmos_factory = cosmos_factory
    return state, BuildContext(state, BuilderSpec("t", (), lambda ctx: None))


def test_port_builds_a_core_store_over_the_overridden_client(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NS_STORE_DATABASE", "ns_db")
    client = FakeClient()
    state, ctx = _context(overrides=CompositionOverrides(cosmos_client_factory=lambda: client))
    store = ctx.port(PortName.aggregate_store)
    assert type(store).__name__ == "CosmosAggregateStore"
    assert getattr(store, "_container").name == "aggregates"  # noqa: B009
    assert ctx.port(ApiPortName.cosmos_client) is client
    assert ctx.cosmos_client() is client
    assert ctx.backends.azure is not None
    # An overridden client is never provisioned or verified by the container step.
    assert ctx.backends.azure.overridden is True
    assert ctx.backends.azure.provisions is False
    assert state.backends is ctx.backends


def test_port_builds_an_api_local_store_with_options(monkeypatch: pytest.MonkeyPatch) -> None:
    client = FakeClient()
    _state, ctx = _context(overrides=CompositionOverrides(cosmos_client_factory=lambda: client))
    store = ctx.port(ApiPortName.capture_policy_store, container="cap")
    assert type(store).__name__ == "CosmosCapturePolicyStore"


def test_unconfigured_cosmos_keeps_todays_reason_code() -> None:
    _state, ctx = _context()
    with pytest.raises(ComponentUnavailableError) as info:
        ctx.port(PortName.aggregate_store)
    assert info.value.reason == "cosmos_unconfigured"
    with pytest.raises(ComponentUnavailableError) as again:
        ctx.cosmos_client()
    assert again.value.reason == "cosmos_unconfigured"


def test_a_settings_built_client_comes_from_the_composition_factory() -> None:
    client = FakeClient()
    calls: list[int] = []

    def from_settings() -> FakeClient:
        calls.append(1)
        return client

    state, ctx = _context(cosmos_factory=from_settings)
    assert ctx.cosmos_client() is client
    assert ctx.cosmos_client() is client  # built once
    assert calls == [1]
    azure = state.get_backends().azure
    assert azure is not None
    assert azure.provisions is True


def test_an_unregistered_core_port_is_platform_backend_missing() -> None:
    _state, ctx = _context(overrides=CompositionOverrides(cosmos_client_factory=FakeClient))
    with pytest.raises(ComponentUnavailableError) as info:
        ctx.port(PortName.event_consumer)
    assert info.value.reason == "platform_backend_missing"


def test_off_azure_every_port_and_the_cosmos_client_are_platform_backend_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(registry_module, "entry_points", lambda *, group: [])
    built: list[int] = []
    overrides = CompositionOverrides(cosmos_client_factory=lambda: built.append(1))
    _state, ctx = _context(Settings(env="local", platform=DeploymentTarget.KUBERNETES), overrides)
    for name in (PortName.audit_store, ApiPortName.job_store):
        with pytest.raises(ComponentUnavailableError) as info:
            ctx.port(name)
        assert info.value.reason == "platform_backend_missing"
    with pytest.raises(ComponentUnavailableError) as info:
        ctx.cosmos_client()
    assert info.value.reason == "platform_backend_missing"
    with pytest.raises(ComponentUnavailableError):
        ctx.cosmos_database()
    assert built == []  # no client was ever requested


def test_an_adapter_factory_receives_the_options(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[Any] = []

    def register(registry: ApiBackendRegistry) -> None:
        def factory(ctx: Any) -> object:
            seen.append((ctx.options["container"], ctx.settings.platform))
            return "adapter-store"

        registry.register(DeploymentTarget.KUBERNETES, ApiPortName.job_store, factory)

    entry = SimpleNamespace(name="fake", load=lambda: register)
    monkeypatch.setattr(registry_module, "entry_points", lambda *, group: [entry])
    _state, ctx = _context(Settings(env="local", platform=DeploymentTarget.KUBERNETES))
    assert ctx.port(ApiPortName.job_store, container="jobs") == "adapter-store"
    assert seen == [("jobs", DeploymentTarget.KUBERNETES)]
