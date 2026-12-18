"""The ``governance_decide`` builder (PRP-114 item 2): ok over the governance plane, disabled
by its switch or when governance or the catalog is missing, failed on invalid settings."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import govpolicy_api_harness as gh  # pyright: ignore[reportMissingImports]
import pytest
from neurosphere_api.governance.decide import DecideService
from neurosphere_api.governance.decide.router import STATE_ATTRIBUTE
from neurosphere_api.runtime.builders import BuildContext, BuilderSpec, default_builders
from neurosphere_api.runtime.builders import governance as governance_builder
from neurosphere_api.runtime.builders import governance_decide as builder
from neurosphere_api.runtime.status import OPTIONAL_COMPONENTS


def _compose(monkeypatch: pytest.MonkeyPatch, *, data: bool = True, **env: str) -> Any:
    def build(ctx: BuildContext) -> None:
        governance_builder.BUILDER.build(ctx)
        builder.build(ctx)

    combined = BuilderSpec(
        "governance+decide", governance_builder.COMPONENTS + builder.COMPONENTS, build
    )
    monkeypatch.setattr(gh, "governance_builder", SimpleNamespace(BUILDER=combined))
    return gh.compose_governance(monkeypatch, data=data, **env)


def _state(parts: Any) -> tuple[str, str | None]:
    entry = parts.composed.registry.get("governance_decide")
    return entry.state, entry.reason


def test_builder_installs_the_service_over_the_plane(monkeypatch: pytest.MonkeyPatch) -> None:
    parts = _compose(monkeypatch)
    assert _state(parts)[0] == "ok"
    assert isinstance(getattr(parts.composed.app.state, STATE_ATTRIBUTE), DecideService)


def test_switch_off_disables_and_the_route_answers_503(monkeypatch: pytest.MonkeyPatch) -> None:
    parts = _compose(monkeypatch, NS_GOVERNANCE_DECIDE_ENABLED="false")
    assert _state(parts)[0] == "disabled"
    assert getattr(parts.composed.app.state, STATE_ATTRIBUTE, None) is None


def test_invalid_setting_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    parts = _compose(monkeypatch, NS_GOVERNANCE_DECIDE_ENABLED="maybe")
    assert _state(parts) == ("failed", builder.SETTINGS_INVALID)


def test_governance_off_disables(monkeypatch: pytest.MonkeyPatch) -> None:
    parts = _compose(monkeypatch, NS_GOVPOLICY_ENABLED="false")
    assert _state(parts)[0] == "disabled"


def test_no_catalog_disables(monkeypatch: pytest.MonkeyPatch) -> None:
    parts = _compose(monkeypatch, data=False)
    assert _state(parts)[0] == "disabled"


def test_component_is_optional_and_runs_after_governance() -> None:
    assert "governance_decide" in OPTIONAL_COMPONENTS
    names = [spec.name for spec in default_builders()]
    assert names.index("governance_decide") > names.index("governance")
