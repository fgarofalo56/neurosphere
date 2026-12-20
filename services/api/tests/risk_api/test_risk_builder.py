"""The ``risk`` runtime builder (PRP-127 item 5): settings, status and the installed plane."""

from __future__ import annotations

from typing import Any

import pytest
from neurosphere_api.runtime.builders import (
    AUDIT_REPOSITORY,
    CATALOG_REPOSITORY,
    BuildContext,
    BuilderSpec,
    default_builders,
)
from neurosphere_api.runtime.builders import risk as builder
from neurosphere_api.runtime.status import OPTIONAL_COMPONENTS
from neurosphere_core.audit import AuditRepository, InMemoryAuditStore
from neurosphere_core.catalog.repo import InMemoryCatalogRepository
from neurosphere_core.cloud import CloudName, Settings
from runtime_api.runtime_helpers import compose  # pyright: ignore[reportMissingImports]


def _data(*, audit: bool = True, catalog: bool = True) -> BuilderSpec:
    def build(ctx: BuildContext) -> None:
        if audit:
            ctx.publish(AUDIT_REPOSITORY, AuditRepository(InMemoryAuditStore()))
        if catalog:
            ctx.publish(CATALOG_REPOSITORY, InMemoryCatalogRepository())
        ctx.ok("audit")

    return BuilderSpec("stub-data", ("audit",), build)


def _compose(monkeypatch: pytest.MonkeyPatch, env: str = "local", **values: str) -> Any:
    for name, value in values.items():
        monkeypatch.setenv(name, value)
    return compose(
        None,
        builders=(_data(), builder.BUILDER),
        settings=Settings(env=env, cloud=CloudName.COMMERCIAL),  # type: ignore[arg-type]
    )


def test_builder_is_optional_and_runs_after_data() -> None:
    names = [spec.name for spec in default_builders()]
    assert names.index("data") < names.index("risk") < names.index("admin")
    assert "risk_register" in OPTIONAL_COMPONENTS
    assert builder.BUILDER.components == ("risk_register",)


def test_local_memory_backend_installs_the_plane(monkeypatch: pytest.MonkeyPatch) -> None:
    composed = _compose(monkeypatch, NS_RISK_REGISTER_BACKEND="memory")
    assert composed.registry.get("risk_register").state == "ok"
    assert composed.app.state.risk_register is not None
    assert composed.app.state.risk_register_off_reason is None


def test_setting_off_disables_without_blocking_readiness(monkeypatch: pytest.MonkeyPatch) -> None:
    composed = _compose(monkeypatch, NS_RISK_REGISTER_ENABLED="false")
    status = composed.registry.get("risk_register")
    assert status.state == "disabled" and not status.blocks_readiness
    assert composed.app.state.risk_register is None
    assert composed.app.state.risk_register_off_reason == "setting_off"


def test_memory_outside_local_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    composed = _compose(monkeypatch, env="dev", NS_RISK_REGISTER_BACKEND="memory")
    status = composed.registry.get("risk_register")
    assert status.state == "failed" and status.reason == "risk_memory_not_local"


def test_invalid_settings_fail(monkeypatch: pytest.MonkeyPatch) -> None:
    composed = _compose(monkeypatch, NS_RISK_REGISTER_BACKEND="postgres")
    status = composed.registry.get("risk_register")
    assert status.state == "failed" and status.reason == "risk_settings_invalid"


def test_missing_upstream_pieces_disable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NS_RISK_REGISTER_BACKEND", "memory")
    composed = compose(
        None,
        builders=(_data(catalog=False), builder.BUILDER),
        settings=Settings(env="local", cloud=CloudName.COMMERCIAL),  # type: ignore[arg-type]
    )
    assert composed.registry.get("risk_register").state == "disabled"
    assert composed.app.state.risk_register_off_reason == "catalog_unavailable"
