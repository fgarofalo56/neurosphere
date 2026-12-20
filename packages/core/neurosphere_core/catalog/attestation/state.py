"""The obligation status machine and the sealing rule (PRP-130 item 1).

``pending -> attested | overdue``; ``overdue -> attested | waived``. ``attested`` and ``waived`` are
SEALED: every replace is refused (``attestation_sealed``), whatever the content. A pending
obligation never jumps to ``waived`` (a non-response is escalated first), and an obligation never
returns to ``pending``. Moves inside a status (a reminder recorded, a review item linked) are
allowed while the obligation is open.

Immutability here is application-level plus audit (clarification 2): the stores have no delete
and refuse replaces of sealed records, and every transition is an audit record. It is not WORM.
"""

from __future__ import annotations

from typing import Final

from neurosphere_core.catalog.attestation.models import (
    ATTESTATION_SEALED,
    Obligation,
    stale,
)

__all__ = ["SEALED_STATUSES", "TRANSITIONS", "check_replace", "is_sealed"]

SEALED_STATUSES: Final = frozenset({"attested", "waived"})
TRANSITIONS: Final[dict[str, frozenset[str]]] = {
    "pending": frozenset({"pending", "overdue", "attested"}),
    "overdue": frozenset({"overdue", "attested", "waived"}),
}
#: Contract fields no replace may change, whatever the status.
_FIXED: Final = (
    "attestation_id",
    "cloud",
    "customer_id",
    "domain_id",
    "subject_id",
    "attestation_kind",
    "campaign_id",
    "due_at",
)


def is_sealed(obligation: Obligation) -> bool:
    return obligation.status in SEALED_STATUSES


def check_replace(current: Obligation, new: Obligation) -> None:
    """Raise unless ``current -> new`` is a legal move. Sealed records never change."""
    if is_sealed(current):
        raise stale(ATTESTATION_SEALED, "an attested or waived record is sealed")
    if new.status not in TRANSITIONS[current.status]:
        raise stale("attestation_transition_refused", "that status move is not allowed")
    before = current.attestation.model_dump(mode="json")
    after = new.attestation.model_dump(mode="json")
    if any(before[k] != after[k] for k in _FIXED):
        raise stale("attestation_fixed_field", "an obligation's identity cannot change")
    if (current.meta.subject_type, current.meta.cycle, current.meta.corrects) != (
        new.meta.subject_type,
        new.meta.cycle,
        new.meta.corrects,
    ):
        raise stale("attestation_fixed_field", "an obligation's identity cannot change")
