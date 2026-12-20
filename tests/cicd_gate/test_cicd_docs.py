"""PRP-129 criteria 7 and 9: the CI/CD guide and its verification record say what the code does
and claim nothing the check cannot back."""

from __future__ import annotations

import re
from pathlib import Path

from neurosphere_core.compliance.claims import scan_for_claims
from neurosphere_core.governance.checks import REASON_CODES

ROOT = Path(__file__).resolve().parents[2]
GUIDE = ROOT / "docs" / "integrations" / "cicd.md"
VERIFICATION = ROOT / "docs" / "integrations" / "cicd-verification.md"
README = ROOT / "integrations" / "github-action" / "README.md"
BUILDER = (
    ROOT / "services" / "api" / "neurosphere_api" / "runtime" / "builders" / "governance_checks.py"
)


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_no_claims() -> None:
    for path in (GUIDE, VERIFICATION, README):
        assert scan_for_claims(_text(path)) == [], path.name


def test_a_pass_is_never_called_an_approval() -> None:
    for path in (GUIDE, README):
        text = _text(path)
        assert "not an approval" in text
        assert not re.search(r"\bpass(es)?\s+(approves|certifies|authori[sz]es)\b", text)
    assert "blocks nothing by itself" in _text(GUIDE)


def test_guide_lists_every_reason_code_and_setting() -> None:
    guide = _text(GUIDE)
    for codes in REASON_CODES.values():
        for code in codes:
            assert f"`{code}`" in guide, code
    for setting in (
        "NS_GOV_CHECK_ENABLED",
        "NS_GOV_CHECK_FAIL_ON",
        "NS_GOV_CHECK_MIN_SEVERITY",
        "NS_GOV_CHECK_RATE_PER_MINUTE",
        "NS_GOV_CHECK_BURST",
        "NS_RISK_ASSESSMENT_REQUIRED_TIERS",
    ):
        assert f"`{setting}`" in guide, setting
        assert setting in _text(BUILDER), setting


def test_guide_covers_the_required_sections() -> None:
    guide = _text(GUIDE)
    for heading in (
        "## API",
        "## Exit codes",
        "## Permission and role",
        "## Operator steps: federated credential (GitHub Actions)",
        "## Azure DevOps recipe",
        "## Jenkins recipe",
    ):
        assert heading in guide
    assert "registration.check" in guide and "data.read" in guide


def test_verification_record_names_sources_dates_and_open_items() -> None:
    record = _text(VERIFICATION)
    assert record.count("2026-12-20") >= 9
    for host in ("docs.github.com", "learn.microsoft.com"):
        assert f"https://{host}/" in record
    for fact in (
        "id-token: write",
        "ACTIONS_ID_TOKEN_REQUEST_URL",
        "https://token.actions.githubusercontent.com",
        "api://AzureADTokenExchange",
        "api://AzureADTokenExchangeUSGov",
        "urn:ietf:params:oauth:client-assertion-type:jwt-bearer",
        "AADSTS70021",
    ):
        assert fact in record, fact
    assert "OPEN" in record and "Not confirmed" in record


def test_recipes_treat_exit_two_and_errors_as_failure() -> None:
    guide = _text(GUIDE)
    assert "--max-redirs 0" in guide
    assert '[ "$STATUS" = "200" ] || exit 2' in guide
    assert "*) exit 2 ;;" in guide
