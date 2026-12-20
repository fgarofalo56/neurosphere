"""PRP-129 criterion 2: the decision table and the settings."""

from __future__ import annotations

import pytest
from neurosphere_core.governance.checks import (
    CHECK_NAMES,
    DEFAULT_FAIL_ON,
    REASON_CODES,
    CheckOutcome,
    CheckSettings,
    decide,
)


def _all(status: str = "pass", **override: str) -> list[CheckOutcome]:
    reasons = {
        "pass": {
            "registered": "registered",
            "approved": "approved",
            "policy_clean": "no_open_violations",
            "risk_assessed": "risk_recorded",
            "safety_evaluated": "safety_evaluated",
        },
    }
    out = []
    for name in CHECK_NAMES:
        st = override.get(name, status)
        reason = {
            "pass": reasons["pass"][name],
            "fail": "check_error" if name != "registered" else "not_registered",
            "unknown": "check_error",
            "not_applicable": "not_registered",
            "warn": "check_error",
        }[st]
        out.append(CheckOutcome(name, st, reason))  # type: ignore[arg-type]
    return out


def test_all_pass_is_pass_zero() -> None:
    d = decide(_all(), DEFAULT_FAIL_ON)
    assert (d.result, d.exit_code) == ("pass", 0)


@pytest.mark.parametrize("name", sorted(DEFAULT_FAIL_ON))
def test_a_required_failure_is_fail_one(name: str) -> None:
    d = decide(_all(**{name: "fail"}), DEFAULT_FAIL_ON)
    assert (d.result, d.exit_code) == ("fail", 1)


@pytest.mark.parametrize("name", sorted(DEFAULT_FAIL_ON))
def test_a_required_unknown_is_warn_two(name: str) -> None:
    d = decide(_all(**{name: "unknown"}), DEFAULT_FAIL_ON)
    assert (d.result, d.exit_code) == ("warn", 2)


def test_failure_beats_unknown() -> None:
    d = decide(_all(registered="unknown", approved="fail"), DEFAULT_FAIL_ON)
    assert (d.result, d.exit_code) == ("fail", 1)


@pytest.mark.parametrize("name", ["risk_assessed", "safety_evaluated"])
@pytest.mark.parametrize("status", ["fail", "unknown", "warn"])
def test_unrequired_checks_report_but_warn_zero(name: str, status: str) -> None:
    d = decide(_all(**{name: status}), DEFAULT_FAIL_ON)
    assert (d.result, d.exit_code) == ("warn", 0)


def test_not_applicable_does_not_lower_the_result() -> None:
    d = decide(_all(approved="not_applicable"), DEFAULT_FAIL_ON)
    assert (d.result, d.exit_code) == ("pass", 0)


def test_fail_on_is_configurable() -> None:
    fail_on = frozenset({"registered", "risk_assessed"})
    d = decide(_all(risk_assessed="fail"), CheckSettings(fail_on=fail_on).fail_on)  # type: ignore[arg-type]
    assert (d.result, d.exit_code) == ("fail", 1)
    d = decide(_all(approved="fail"), CheckSettings(fail_on=fail_on).fail_on)  # type: ignore[arg-type]
    assert (d.result, d.exit_code) == ("warn", 0)


def test_settings_defaults_follow_the_owner_decisions() -> None:
    s = CheckSettings()
    assert s.fail_on == frozenset({"registered", "approved", "policy_clean"})
    assert s.min_severity == "high"
    assert s.required_assessment_tiers == frozenset()


def test_settings_refuse_unknown_names() -> None:
    with pytest.raises(ValueError):
        CheckSettings(fail_on=frozenset({"registered", "bogus"}))  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        CheckSettings(min_severity="extreme")  # type: ignore[arg-type]


def test_outcomes_refuse_reason_codes_outside_the_vocabulary() -> None:
    with pytest.raises(ValueError):
        CheckOutcome("approved", "pass", "registered")
    for name, codes in REASON_CODES.items():
        for code in codes:
            assert code.islower() and " " not in code
            CheckOutcome(name, "unknown", code)
