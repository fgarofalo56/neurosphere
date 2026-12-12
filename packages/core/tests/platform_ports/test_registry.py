"""PRP-85 item 3: Backends registry and entry-point loading."""

from __future__ import annotations

from collections.abc import Callable

import neurosphere_core.platform.registry as registry_module
import pytest
from neurosphere_core.cloud import CloudName, load_settings
from neurosphere_core.platform import DeploymentTarget, platform_profile_for
from neurosphere_core.platform.errors import PortUnavailableError
from neurosphere_core.platform.registry import (
    BackendContext,
    BackendRegistry,
    Backends,
    PortName,
)


def _ctx(monkeypatch: pytest.MonkeyPatch) -> BackendContext:
    for key in ("NS_ENV", "NS_CLOUD", "NS_PLATFORM"):
        monkeypatch.delenv(key, raising=False)
    return BackendContext(
        settings=load_settings(),
        platform_profile=platform_profile_for(DeploymentTarget.AZURE, CloudName.COMMERCIAL),
        environ={},
    )


def test_port_names_are_stable_snake_case() -> None:
    required = {
        "catalog_backend", "policy_store", "audit_store", "event_publisher", "event_consumer",
        "object_store", "search", "index_sink", "token_provider", "secret_reader",
        "model_adapter", "judge", "telemetry_exporter", "siem_sink", "analytics",
    }  # fmt: skip
    values = {p.value for p in PortName}
    assert required <= values
    assert all(p.value == p.name and p.value.islower() for p in PortName)


def test_unregistered_port_raises_platform_backend_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    backends = BackendRegistry().for_target(DeploymentTarget.AWS)
    assert isinstance(backends, Backends)
    assert backends.target is DeploymentTarget.AWS
    assert backends.supports(PortName.search) is False
    with pytest.raises(PortUnavailableError) as info:
        backends.create(PortName.search, _ctx(monkeypatch))
    assert info.value.reason == "platform_backend_missing"


def test_registered_factory_receives_context(monkeypatch: pytest.MonkeyPatch) -> None:
    registry = BackendRegistry()
    seen: list[BackendContext] = []

    def factory(ctx: BackendContext) -> object:
        seen.append(ctx)
        return "built"

    registry.register(DeploymentTarget.GCP, PortName.judge, factory)
    backends = registry.for_target(DeploymentTarget.GCP)
    ctx = _ctx(monkeypatch)
    assert backends.supports(PortName.judge)
    assert backends.create(PortName.judge, ctx) == "built"
    assert seen == [ctx]
    # Other targets are unaffected.
    assert not registry.for_target(DeploymentTarget.AZURE).supports(PortName.judge)


def test_late_registration_visible_to_handed_out_backends(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    registry = BackendRegistry()
    backends = registry.for_target(DeploymentTarget.KUBERNETES)
    registry.register(DeploymentTarget.KUBERNETES, PortName.siem_sink, lambda ctx: 1)
    assert backends.create(PortName.siem_sink, _ctx(monkeypatch)) == 1


def test_duplicate_registration_raises() -> None:
    registry = BackendRegistry()
    registry.register(DeploymentTarget.AZURE, PortName.search, lambda ctx: 1)
    with pytest.raises(ValueError, match="already registered"):
        registry.register(DeploymentTarget.AZURE, PortName.search, lambda ctx: 2)
    registry.register(DeploymentTarget.AWS, PortName.search, lambda ctx: 3)  # other target ok


class _EntryPoint:
    def __init__(self, name: str, loaded: object) -> None:
        self.name = name
        self._loaded = loaded

    def load(self) -> object:
        if isinstance(self._loaded, Exception):
            raise self._loaded
        return self._loaded


def _patch_entry_points(
    monkeypatch: pytest.MonkeyPatch, eps: list[_EntryPoint], groups: list[str]
) -> None:
    def fake(*, group: str) -> list[_EntryPoint]:
        groups.append(group)
        return eps

    monkeypatch.setattr(registry_module, "entry_points", fake)


def test_load_entry_points_zero_is_noop(monkeypatch: pytest.MonkeyPatch) -> None:
    groups: list[str] = []
    _patch_entry_points(monkeypatch, [], groups)
    registry = BackendRegistry()
    registry.load_entry_points()
    assert groups == ["neurosphere.backends"]
    assert not registry.for_target(DeploymentTarget.AZURE).supports(PortName.search)


def test_load_entry_points_real_group_is_safe() -> None:
    BackendRegistry().load_entry_points()  # no adapter packages installed yet: nothing registered


def test_load_entry_points_calls_each_register(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    def make(name: str, port: PortName) -> Callable[[BackendRegistry], None]:
        def register(registry: BackendRegistry) -> None:
            calls.append(name)
            registry.register(DeploymentTarget.AWS, port, lambda ctx: name)

        return register

    groups: list[str] = []
    _patch_entry_points(
        monkeypatch,
        [_EntryPoint("a", make("a", PortName.search)), _EntryPoint("b", make("b", PortName.judge))],
        groups,
    )
    registry = BackendRegistry()
    registry.load_entry_points(group="custom.group")
    assert groups == ["custom.group"]
    assert calls == ["a", "b"]
    aws = registry.for_target(DeploymentTarget.AWS)
    assert aws.supports(PortName.search) and aws.supports(PortName.judge)


def test_failing_entry_point_raises_with_its_name(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(registry: BackendRegistry) -> None:
        raise RuntimeError("kaput")

    _patch_entry_points(monkeypatch, [_EntryPoint("bad-adapter", boom)], [])
    with pytest.raises(RuntimeError, match="bad-adapter") as info:
        BackendRegistry().load_entry_points()
    assert isinstance(info.value.__cause__, RuntimeError)

    _patch_entry_points(monkeypatch, [_EntryPoint("unloadable", ImportError("nope"))], [])
    with pytest.raises(RuntimeError, match="unloadable"):
        BackendRegistry().load_entry_points()
