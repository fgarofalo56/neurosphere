"""Incident state machine (PRP-132 item 1).

``open -> acknowledged -> resolved``, ``open -> resolved``, and ``reopen`` (``resolved -> open``;
the contract has no separate reopened status: "A reopened incident returns to open").
``mitigated`` is accepted as a stored status and may move to ``resolved``. ``closed`` is final.

A resolved or closed incident refuses every change but ``reopen`` (409
``incident_resolved``); any other illegal move is 409 ``incident_illegal_transition``.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Final, Literal

from neurosphere_core.errors import StaleVersionError
from neurosphere_core.incidents.models import (
    ACTIVE_STATUSES,
    ILLEGAL_TRANSITION,
    INCIDENT_RESOLVED,
)

__all__ = ["EDITABLE", "TRANSITIONS", "Move", "check_editable", "check_transition", "target_of"]

Move = Literal["acknowledge", "resolve", "reopen"]

#: status -> moves allowed from it.
TRANSITIONS: Final[Mapping[str, frozenset[str]]] = {
    "open": frozenset({"acknowledge", "resolve"}),
    "acknowledged": frozenset({"resolve"}),
    "mitigated": frozenset({"resolve"}),
    "resolved": frozenset({"reopen"}),
    "closed": frozenset(),
}
_TARGET: Final[Mapping[str, str]] = {
    "acknowledge": "acknowledged",
    "resolve": "resolved",
    "reopen": "open",
}
#: Statuses in which assign and comment are accepted.
EDITABLE: Final = ACTIVE_STATUSES


def target_of(move: Move) -> str:
    return _TARGET[move]


def check_transition(status: str, move: Move) -> str:
    """The status after ``move`` from ``status``; raises 409 when the move is not allowed."""
    if move in TRANSITIONS.get(status, frozenset()):
        return _TARGET[move]
    if status in ("resolved", "closed"):
        raise StaleVersionError("the incident is resolved", reason=INCIDENT_RESOLVED)
    raise StaleVersionError("this status change is not allowed", reason=ILLEGAL_TRANSITION)


def check_editable(status: str) -> None:
    """Assign and comment need an active incident (409 ``incident_resolved`` otherwise)."""
    if status not in EDITABLE:
        raise StaleVersionError("the incident is resolved", reason=INCIDENT_RESOLVED)
