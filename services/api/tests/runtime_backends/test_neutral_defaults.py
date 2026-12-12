"""PRP-89 item 6: the vendor-neutral audit search default of a non-Azure target."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import neurosphere_core.platform.registry as registry_module
import pytest
from neurosphere_api.audit.search_store import AuditSearchStore, RepositoryAuditSearchStore
from neurosphere_api.runtime.backends import (
    ApiBackendContext,
    ApiBackendRegistry,
    ApiBackends,
    ApiPortName,
    select_backends,
)
from neurosphere_api.runtime.backends.azure import AZURE_API_FACTORIES
from neurosphere_core.audit import InMemoryAuditStore
from neurosphere_core.cloud import Settings
from neurosphere_core.platform import DeploymentTarget
from neurosphere_core.platform.errors import PortUnavailableError
from neurosphere_core.platform.registry import PortName

TARGET = DeploymentTarget.KUBERNETES


def _select(monkeypatch: pytest.MonkeyPatch, **ports: Any) -> ApiBackends:
    """The selection with one adapter package that registers ``ports``."""

    def register(registry: ApiBackendRegistry) -> None:
        for name, factory in ports.items():
            port: Any = PortName[name] if name in PortName.__members__ else ApiPortName[name]
            registry.register(TARGET, port, factory)

    entry = SimpleNamespace(name="fake", load=lambda: register)
    monkeypatch.setattr(registry_module, "entry_points", lambda *, group: [entry])
    return select_backends(Settings(env="local", platform=TARGET))


def _context(**options: Any) -> ApiBackendContext:
    settings = Settings(env="local", platform=TARGET)
    return ApiBackendContext(
        settings=settings,
        platform_profile=settings.platform_profile,
        environ={},
        options=options,
    )


def test_the_search_store_reads_the_targets_audit_store(monkeypatch: pytest.MonkeyPatch) -> None:
    store, seen = InMemoryAuditStore(), []

    def audit_store(ctx: Any) -> object:
        seen.append(dict(ctx.options))
        return store

    backends = _select(monkeypatch, audit_store=audit_store)
    search = backends.create(ApiPortName.audit_search_store, _context(container="audit"))
    assert isinstance(search, RepositoryAuditSearchStore)
    assert isinstance(search, AuditSearchStore)
    assert search._repository._store is store  # pyright: ignore[reportPrivateUsage]
    assert seen == [{"container": "audit"}]  # the adapter decides whether the name is its own


def test_options_are_strict_and_a_refused_container_stays_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def audit_store(ctx: Any) -> object:
        raise PortUnavailableError("fakestore_config", "not my container")

    backends = _select(monkeypatch, audit_store=audit_store)
    with pytest.raises(TypeError, match="contaner"):
        backends.create(ApiPortName.audit_search_store, _context(contaner="audit"))
    with pytest.raises(PortUnavailableError) as caught:
        backends.create(ApiPortName.audit_search_store, _context(container="elsewhere"))
    assert caught.value.reason == "fakestore_config"


def test_a_target_with_its_own_search_store_keeps_it(monkeypatch: pytest.MonkeyPatch) -> None:
    backends = _select(
        monkeypatch,
        audit_store=lambda ctx: InMemoryAuditStore(),
        audit_search_store=lambda ctx: "its own",
    )
    assert backends.create(ApiPortName.audit_search_store, _context()) == "its own"


def test_no_audit_store_means_no_default(monkeypatch: pytest.MonkeyPatch) -> None:
    backends = _select(monkeypatch, policy_store=lambda ctx: "policy")
    assert [port for port in (*PortName, *ApiPortName) if backends.supports(port)] == [
        PortName.policy_store
    ]


def test_azure_keeps_its_own_factory() -> None:
    backends = select_backends(Settings(env="local"))
    factories = backends._view._factories  # type: ignore[attr-defined]
    search = ApiPortName.audit_search_store
    assert factories[search] is AZURE_API_FACTORIES[search]
