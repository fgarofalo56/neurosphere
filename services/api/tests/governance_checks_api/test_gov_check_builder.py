"""The ``governance_checks`` runtime builder (PRP-129 item 4): settings, status, the switch-off
404 and the absent-plane ``unknown`` answers."""

from __future__ import annotations

from typing import Any

import pytest
from neurosphere_api.governance.checks import GovCheckPlane, configure_governance_checks
from neurosphere_api.runtime.builders import (
    CATALOG_REPOSITORY,
    BuildContext,
    BuilderSpec,
    default_builders,
)
from neurosphere_api.runtime.builders import governance_checks as builder
from neurosphere_api.runtime.status import OPTIONAL_COMPONENTS
from neurosphere_core.catalog.repo import InMemoryCatalogRepository
from neurosphere_core.cloud import CloudName, Settings
from runtime_api.runtime_helpers import compose  # pyright: ignore[reportMissingImports]

from .gov_check_support import CI_APP, build


def _data(*, catalog: bool = True) -> BuilderSpec:
    def build_data(ctx: BuildContext) -> None:
        if catalog:
            ctx.publish(CATALOG_REPOSITORY, InMemoryCatalogRepository())
        ctx.ok("audit")

    return BuilderSpec("stub-data", ("audit",), build_data)


def _compose(monkeypatch: pytest.MonkeyPatch, *, catalog: bool = True, **values: str) -> Any:
    for name, value in values.items():
        monkeypatch.setenv(name, value)
    return compose(
        None,
        builders=(_data(catalog=catalog), builder.BUILDER),
        settings=Settings(env="local", cloud=CloudName.COMMERCIAL),  # type: ignore[arg-type]
    )


def test_builder_is_optional_and_runs_after_the_planes_it_reads() -> None:
    names = [spec.name for spec in default_builders()]
    assert names.index("risk") < names.index("governance_checks")
    assert names.index("governance") < names.index("governance_checks")
    assert names.index("catalog_revisions") < names.index("governance_checks")
    assert "governance_checks" in OPTIONAL_COMPONENTS
    assert builder.BUILDER.components == ("governance_checks",)


def test_defaults_install_the_plane(monkeypatch: pytest.MonkeyPatch) -> None:
    composed = _compose(monkeypatch)
    assert composed.registry.get("governance_checks").state == "ok"
    plane = composed.app.state.governance_checks
    assert isinstance(plane, GovCheckPlane)
    settings = plane.checker.settings
    assert settings.fail_on == frozenset({"registered", "approved", "policy_clean"})
    assert settings.min_severity == "high"
    assert settings.required_assessment_tiers == frozenset()
    assert (plane.limiter.rate_per_minute, plane.limiter.burst) == (60, 20)


def test_settings_are_read(monkeypatch: pytest.MonkeyPatch) -> None:
    composed = _compose(
        monkeypatch,
        NS_GOV_CHECK_FAIL_ON="registered,risk_assessed",
        NS_GOV_CHECK_MIN_SEVERITY="medium",
        NS_GOV_CHECK_RATE_PER_MINUTE="10",
        NS_GOV_CHECK_BURST="3",
        NS_RISK_ASSESSMENT_REQUIRED_TIERS="high, prohibited",
    )
    plane = composed.app.state.governance_checks
    settings = plane.checker.settings
    assert settings.fail_on == frozenset({"registered", "risk_assessed"})
    assert settings.min_severity == "medium"
    assert settings.required_assessment_tiers == frozenset({"high", "prohibited"})
    assert (plane.limiter.rate_per_minute, plane.limiter.burst) == (10, 3)


def test_setting_off_disables_and_leaves_no_plane(monkeypatch: pytest.MonkeyPatch) -> None:
    composed = _compose(monkeypatch, NS_GOV_CHECK_ENABLED="false")
    status = composed.registry.get("governance_checks")
    assert status.state == "disabled" and not status.blocks_readiness
    assert composed.app.state.governance_checks is None


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("NS_GOV_CHECK_FAIL_ON", "registered,bogus"),
        ("NS_GOV_CHECK_MIN_SEVERITY", "extreme"),
        ("NS_GOV_CHECK_RATE_PER_MINUTE", "0"),
        ("NS_RISK_ASSESSMENT_REQUIRED_TIERS", "huge"),
    ],
)
def test_invalid_settings_fail(monkeypatch: pytest.MonkeyPatch, name: str, value: str) -> None:
    monkeypatch.setenv(name, value)
    composed = _compose(monkeypatch)
    status = composed.registry.get("governance_checks")
    assert status.state == "failed" and status.reason == "governance_checks_settings_invalid"
    assert composed.app.state.governance_checks is None


def test_no_catalog_disables(monkeypatch: pytest.MonkeyPatch) -> None:
    composed = _compose(monkeypatch, catalog=False)
    assert composed.registry.get("governance_checks").state == "disabled"


def test_absent_planes_report_unknown_never_pass(monkeypatch: pytest.MonkeyPatch) -> None:
    """The real adapters over an app with no policy plane and no risk register."""
    from neurosphere_api.governance.checks.readers import (
        CatalogRepositoryReader,
        PolicyApprovalReader,
        PolicyViolationReader,
        RiskRegisterAdapter,
    )
    from neurosphere_core.governance.checks import RegistrationChecker

    w = build()
    app = w.world.h.app
    for attr in ("governance_policy", "catalog_registration_factory", "risk_register"):
        setattr(app.state, attr, None)
    checker = RegistrationChecker(
        CatalogRepositoryReader(w.world.repo),
        approvals=PolicyApprovalReader(app),
        violations=PolicyViolationReader(app),
        risk=RiskRegisterAdapter(app),
    )
    configure_governance_checks(
        app, GovCheckPlane(checker=checker, limiter=w.plane.limiter, clock=w.plane.clock)
    )
    payload = w.post(CI_APP).json()
    codes = {c["check"]: (c["status"], c["reason_code"]) for c in payload["checks"]}
    assert codes["policy_clean"] == ("unknown", "policy_plane_unavailable")
    assert codes["risk_assessed"] == ("unknown", "risk_register_unavailable")
    assert codes["safety_evaluated"] == ("unknown", "safety_records_unavailable")
    assert codes["approved"] == ("pass", "approved")  # recorded on the version itself
    assert (payload["result"], payload["exit_code"]) == ("warn", 2)
