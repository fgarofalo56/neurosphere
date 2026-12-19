"""Content guard, hosts, verification tie-in, live check and conformance (PRP-123 items 5 and 6)."""

from __future__ import annotations

import re
import socket
from dataclasses import replace
from pathlib import Path

import pytest
from neurosphere_connector import NotBuiltConnector
from neurosphere_connector.contract_kit import check_connector_contract
from neurosphere_connector_github_copilot import DESCRIPTOR, live_check
from neurosphere_connector_github_copilot.guard import ContentGuardError, assert_aggregate_only
from neurosphere_connector_github_copilot.models import DayRecord, Seat
from neurosphere_connector_github_copilot.signals import SIGNALS

from .gh_fakes import day_record, seat

ROOT = Path(__file__).resolve().parents[2]
PACKAGE = ROOT / "neurosphere_connector_github_copilot"
VERIFICATION = ROOT.parents[2] / "docs" / "connectors" / "verification" / "github-copilot.md"


def test_person_and_content_fields_are_not_modelled() -> None:
    assert not {"login", "name", "email"} & set(Seat.model_fields)
    dumped = (
        Seat.model_validate(seat(1)).model_dump_json()
        + DayRecord.model_validate(day_record("2026-12-17")).model_dump_json()
    )
    for marker in ("synthetic-login", "example.test", "SYNTHETIC", "Synthetic Name", "user_login"):
        assert marker not in dumped
    assert not {"user_login", "user_id", "totals_by_language_model", "prompt"} & set(
        DayRecord.model_fields
    )


@pytest.mark.parametrize(
    "document",
    [
        {"report_id": "x", "metrics": [{"feature": "a@b.test"}]},
        {"report_id": "https://x.example.test/y"},
        {"unknown_key": "x"},
        {"metrics": [{"feature": "Has Space"}]},
    ],
)
def test_the_output_guard_rejects_content_shaped_outputs(document: dict[str, object]) -> None:
    with pytest.raises(ContentGuardError):
        assert_aggregate_only(document)


def test_the_output_guard_accepts_an_aggregate() -> None:
    assert_aggregate_only({"report_id": "ghcopilot-seats-gh-a-20261219", "metrics": [{"value": 1}]})


def test_audit_events_are_not_built_and_say_why() -> None:
    audit = next(s for s in SIGNALS if s.name == "audit_events")
    assert audit.status == "not_built" and "OPEN" in audit.note
    manifest = DESCRIPTOR.conformance_factory().manifest
    assert "audit_events" not in manifest.capabilities
    assert "usage_reports" in manifest.capabilities
    assert DESCRIPTOR.emits_events is False


def test_clouds_hosts_and_scopes_come_from_the_verification_file() -> None:
    text = VERIFICATION.read_text(encoding="utf-8")
    assert DESCRIPTOR.supported_clouds == ("commercial",)
    assert DESCRIPTOR.token_scopes == ()
    for host in DESCRIPTOR.allowed_hosts:
        assert host in text
    assert "read:org" in text
    assert re.search(r"githubusercontent\.com", text) is not None


def test_no_url_literal_is_missing_from_the_verification_file() -> None:
    text = VERIFICATION.read_text(encoding="utf-8")
    literal = re.compile(r"https?://[^\s\"'`)>]+")
    for path in PACKAGE.glob("*.py"):
        for found in literal.findall(path.read_text(encoding="utf-8")):
            assert found in text, f"{path.name}: {found} is not in the verification file"


def test_no_write_endpoint_or_verb_exists_in_the_package() -> None:
    source = "".join(p.read_text(encoding="utf-8") for p in PACKAGE.glob("*.py"))
    for forbidden in ("selected_users", "selected_teams", '"POST"', '"DELETE"', "admin:org"):
        assert forbidden not in source


def test_descriptor_settings_never_name_content_or_secret_fields() -> None:
    assert set(DESCRIPTOR.settings) == {"organization", "seats_enabled", "usage_enabled"}
    assert DESCRIPTOR.credential_kinds == ("key_vault_secret",)
    assert DESCRIPTOR.status == "built"


def test_no_real_socket_is_opened_by_these_tests(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_a: object, **_k: object) -> None:
        raise AssertionError("no socket")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    assert DESCRIPTOR.conformance_factory().manifest.supported_clouds


async def test_the_connector_passes_the_contract_kit() -> None:
    assert await check_connector_contract(DESCRIPTOR.conformance_factory()) == []


async def test_a_broken_variant_is_rejected_by_the_kit() -> None:
    class NoHealth(NotBuiltConnector):
        health = None  # type: ignore[assignment]

    manifest = DESCRIPTOR.conformance_factory().manifest
    broken = replace(DESCRIPTOR, conformance_factory=lambda: NoHealth(manifest))
    codes = {v.code for v in await check_connector_contract(broken.conformance_factory())}
    assert "health_missing" in codes


def test_live_check_refuses_without_approval_budget_organization_and_operator(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("NS_LIVE_APPROVED", raising=False)
    assert live_check.main([]) == 2
    monkeypatch.setenv("NS_LIVE_APPROVED", "1")
    assert live_check.main(["--organization", "synthetic-org", "--operator", "op1"]) == 2
    assert live_check.main(["--budget-cap-usd", "5", "--operator", "op1"]) == 2
    assert live_check.main(["--budget-cap-usd", "5", "--organization", "synthetic-org"]) == 2
    ok = ["--budget-cap-usd", "5", "--organization", "synthetic-org", "--operator", "op1"]
    assert live_check.main(ok) == 3
    assert "OPEN" in capsys.readouterr().out
