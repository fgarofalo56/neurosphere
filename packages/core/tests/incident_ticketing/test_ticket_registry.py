"""PRP-133 AC "ServiceNow and Jira": registered not_built with the verification reason."""

from __future__ import annotations

from pathlib import Path

import pytest
from neurosphere_core.errors import CapabilityUnavailableError
from neurosphere_core.incidents.ticketing import (
    TICKET_SYSTEM_NOT_BUILT,
    TICKET_SYSTEM_UNKNOWN,
    TicketSystemRegistry,
)
from neurosphere_core.incidents.ticketing.linker import issue_number_of, web_url_for

ROOT = Path(__file__).resolve().parents[4]


def test_rows_and_status() -> None:
    rows = {row.system: row for row in TicketSystemRegistry().rows()}
    assert set(rows) == {"github_issues", "servicenow", "jira"}
    assert rows["github_issues"].status == "built"
    assert rows["github_issues"].connector == "github-issues"
    for name in ("servicenow", "jira"):
        assert rows[name].status == "not_built"
        assert rows[name].connector is None
        reason = rows[name].reason
        assert reason is not None and rows[name].verification_file in reason


@pytest.mark.parametrize("system", ["servicenow", "jira"])
def test_not_built_systems_are_refused_with_their_reason(system: str) -> None:
    registry = TicketSystemRegistry()
    with pytest.raises(CapabilityUnavailableError) as caught:
        registry.require_built(system)
    row = registry.get(system)
    assert row is not None and row.reason is not None
    assert caught.value.reason == TICKET_SYSTEM_NOT_BUILT
    assert row.reason in str(caught.value)


def test_unknown_system_is_refused() -> None:
    with pytest.raises(CapabilityUnavailableError) as caught:
        TicketSystemRegistry().require_built("pagerduty")
    assert caught.value.reason == TICKET_SYSTEM_UNKNOWN


def test_reasons_match_the_verification_files() -> None:
    for row in TicketSystemRegistry().rows():
        text = " ".join((ROOT / row.verification_file).read_text(encoding="utf-8").split())
        if row.reason is not None:
            short = row.reason.split(" (")[0]
            assert short in text, row.system


def test_web_url_and_issue_number_helpers() -> None:
    assert web_url_for("api.github.com", "o/r", 7) == "https://github.com/o/r/issues/7"
    assert web_url_for("api.octo.ghe.com", "o/r", 7) == "https://octo.ghe.com/o/r/issues/7"
    assert web_url_for("ghes.example.test", "o/r", 7) == "https://ghes.example.test/o/r/issues/7"
    assert issue_number_of({"version_after": "issue-42"}) == 42
    assert issue_number_of({"version_after": "issue-0"}) is None
    assert issue_number_of({"version_after": None}) is None
    assert issue_number_of(None) is None
