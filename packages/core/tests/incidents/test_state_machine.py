"""Incident lifecycle (PRP-132 AC4 at unit level): legal moves, 409 reason codes."""

from __future__ import annotations

import pytest
from neurosphere_core.errors import StaleVersionError
from neurosphere_core.incidents import check_editable, check_transition


@pytest.mark.parametrize(
    ("status", "move", "after"),
    [
        ("open", "acknowledge", "acknowledged"),
        ("open", "resolve", "resolved"),
        ("acknowledged", "resolve", "resolved"),
        ("mitigated", "resolve", "resolved"),
        ("resolved", "reopen", "open"),
    ],
)
def test_legal_moves(status: str, move: str, after: str) -> None:
    assert check_transition(status, move) == after  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("status", "move", "reason"),
    [
        ("acknowledged", "acknowledge", "incident_illegal_transition"),
        ("open", "reopen", "incident_illegal_transition"),
        ("resolved", "acknowledge", "incident_resolved"),
        ("resolved", "resolve", "incident_resolved"),
        ("closed", "reopen", "incident_resolved"),
    ],
)
def test_illegal_moves_are_409_with_a_reason(status: str, move: str, reason: str) -> None:
    with pytest.raises(StaleVersionError) as caught:
        check_transition(status, move)  # type: ignore[arg-type]
    assert caught.value.reason == reason


@pytest.mark.parametrize("status", ["resolved", "closed"])
def test_a_resolved_incident_refuses_edits(status: str) -> None:
    with pytest.raises(StaleVersionError) as caught:
        check_editable(status)
    assert caught.value.reason == "incident_resolved"


@pytest.mark.parametrize("status", ["open", "acknowledged", "mitigated"])
def test_an_active_incident_accepts_edits(status: str) -> None:
    check_editable(status)
