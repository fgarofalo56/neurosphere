"""The ``cards`` runtime builder (PRP-131 item 4): settings, status and the installed planes."""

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
from neurosphere_api.runtime.builders import cards as builder
from neurosphere_api.runtime.status import OPTIONAL_COMPONENTS
from neurosphere_core.audit import AuditRepository, InMemoryAuditStore
from neurosphere_core.cards import CardBuilder
from neurosphere_core.catalog.repo import InMemoryCatalogRepository
from neurosphere_core.cloud import CloudName, Settings
from neurosphere_core.evaluation.safety import SafetyRecordService
from runtime_api.runtime_helpers import compose  # pyright: ignore[reportMissingImports]


def _data(*, audit: bool = True, catalog: bool = True) -> BuilderSpec:
    def build(ctx: BuildContext) -> None:
        if audit:
            ctx.publish(AUDIT_REPOSITORY, AuditRepository(InMemoryAuditStore()))
        if catalog:
            ctx.publish(CATALOG_REPOSITORY, InMemoryCatalogRepository())
        ctx.ok("audit")

    return BuilderSpec("stub-data", ("audit",), build)


def _compose(
    monkeypatch: pytest.MonkeyPatch,
    env: str = "local",
    *,
    data: BuilderSpec | None = None,
    **v: str,
) -> Any:
    for name, value in v.items():
        monkeypatch.setenv(name, value)
    return compose(
        None,
        builders=(data or _data(), builder.BUILDER),
        settings=Settings(env=env, cloud=CloudName.COMMERCIAL),  # type: ignore[arg-type]
    )


def test_builder_is_optional_and_runs_after_the_planes_it_reads() -> None:
    names = [spec.name for spec in default_builders()]
    for earlier in ("data", "risk", "governance", "governance_checks"):
        assert names.index(earlier) < names.index("cards")
    assert names.index("cards") < names.index("admin")
    assert builder.BUILDER.components == ("safety_evaluations", "cards")
    assert {"safety_evaluations", "cards"} <= set(OPTIONAL_COMPONENTS)


def test_local_memory_backend_installs_both(monkeypatch: pytest.MonkeyPatch) -> None:
    composed = _compose(monkeypatch, NS_CARDS_BACKEND="memory")
    for name in ("safety_evaluations", "cards"):
        assert composed.registry.get(name).state == "ok"
    assert isinstance(composed.app.state.safety_evaluations, SafetyRecordService)
    assert isinstance(composed.app.state.card_builder, CardBuilder)
    assert composed.app.state.safety_evaluations_off_reason is None
    # No risk, policy or evaluation plane here: those sources are simply absent.
    assert composed.app.state.card_builder.sources.risk is None
    assert composed.app.state.card_builder.sources.violations is None


def test_setting_off_disables_both_without_blocking_readiness(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    composed = _compose(monkeypatch, NS_CARDS_ENABLED="false")
    for name in ("safety_evaluations", "cards"):
        status = composed.registry.get(name)
        assert status.state == "disabled" and not status.blocks_readiness
    assert composed.app.state.safety_evaluations is None
    assert composed.app.state.card_builder is None
    assert composed.app.state.card_builder_off_reason == "setting_off"


def test_memory_outside_local_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    composed = _compose(monkeypatch, env="dev", NS_CARDS_BACKEND="memory")
    for name in ("safety_evaluations", "cards"):
        status = composed.registry.get(name)
        assert status.state == "failed" and status.reason == "cards_memory_not_local"


def test_invalid_settings_fail(monkeypatch: pytest.MonkeyPatch) -> None:
    composed = _compose(monkeypatch, NS_CARDS_BACKEND="postgres")
    status = composed.registry.get("cards")
    assert status.state == "failed" and status.reason == "cards_settings_invalid"


def test_without_a_catalog_both_are_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    composed = _compose(monkeypatch, data=_data(catalog=False), NS_CARDS_BACKEND="memory")
    for name in ("safety_evaluations", "cards"):
        assert composed.registry.get(name).state == "disabled"
    assert composed.app.state.card_builder_off_reason == "catalog_unavailable"


def test_without_audit_only_the_records_are_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    composed = _compose(monkeypatch, data=_data(audit=False), NS_CARDS_BACKEND="memory")
    assert composed.registry.get("safety_evaluations").state == "disabled"
    assert composed.app.state.safety_evaluations_off_reason == "audit_unavailable"
    assert composed.registry.get("cards").state == "ok"
    assert composed.app.state.card_builder.sources.safety is None


def test_cosmos_unavailable_outside_local_disables_the_records_and_boots(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    composed = _compose(monkeypatch, env="dev")
    status = composed.registry.get("safety_evaluations")
    assert status.state == "disabled" and not status.blocks_readiness
    assert composed.app.state.safety_evaluations is None
    assert isinstance(composed.app.state.safety_evaluations_off_reason, str)
    assert composed.registry.get("cards").state == "ok"
