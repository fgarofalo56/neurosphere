"""Showback and chargeback rules (PRP-134 item 1, owner decision GD-40 of 2026-11-16).

* ``showback``: every entry counts, with its authoritative amount of whatever kind. Estimated and
  invoiced amounts are reported apart and never added together.
* ``chargeback``: only entries whose authoritative kind is ``invoiced`` AND whose billing period
  has ended count. Everything else is *pending invoice*, shown beside the figures and never in
  them. An invoiced entry with no period end cannot be shown to be closed, so it stays pending.

"Ended" means the entry's ``period_end`` (the latest billing period end among its observations,
an inclusive calendar date) is before ``today``. ``today`` is injected so tests are deterministic.
"""

from __future__ import annotations

from datetime import date
from typing import Final, Literal

from neurosphere_core.ledger import LedgerEntry

__all__ = [
    "BASIS",
    "Mode",
    "counts_in_mode",
    "pending_reason",
    "period_closed",
]

Mode = Literal["showback", "chargeback"]

PendingReason = Literal["estimated", "period_open", "period_unknown", "no_amount"]

BASIS: Final[dict[str, str]] = {
    "showback": (
        "Showback: every ledger entry of the domain in the window, grouped by the cost center the "
        "entry carries. Each amount is the entry's authoritative amount and is labelled estimated "
        "or invoiced; the two are never added together. Entries with no cost center, or whose "
        "observations name different cost centers, are shown as unallocated."
    ),
    "chargeback": (
        "Chargeback: only entries whose authoritative amount is invoiced and whose billing period "
        "has ended, grouped by cost center. Estimated entries and invoiced entries whose period "
        "is still open or unknown are listed as pending invoice and are not in the figures."
    ),
}


def period_closed(entry: LedgerEntry, today: date) -> bool:
    """True when the entry's billing period is known and ended before ``today``."""
    return entry.period_end is not None and entry.period_end < today


def pending_reason(entry: LedgerEntry, today: date) -> PendingReason | None:
    """Why ``entry`` is not chargeable yet, or ``None`` when it is."""
    if entry.authoritative_amount is None:
        return "no_amount"
    if entry.authoritative_kind != "invoiced":
        return "estimated"
    if entry.period_end is None:
        return "period_unknown"
    if not period_closed(entry, today):
        return "period_open"
    return None


def counts_in_mode(entry: LedgerEntry, mode: Mode, today: date) -> bool:
    """Whether ``entry`` is in the figures of ``mode``."""
    if mode == "showback":
        return True
    return pending_reason(entry, today) is None
