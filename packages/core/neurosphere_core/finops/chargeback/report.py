"""Group ledger entries by cost center (PRP-134 item 1).

Pure and synchronous: the caller lists the customer's entries for the window and passes them with
the domain ids it may read. Nothing here reads a store, so scope is decided once, by the caller:
an entry of another customer or of a domain outside ``domain_ids`` never reaches a row, a total,
the unallocated row, a coverage figure or a count.

Rules:

* Money is ``Decimal`` and leaves as a plain string. Unknown is ``None``, never 0.
* One currency per report. Entries whose amount is in another currency are not in the figures;
  they are counted per currency in ``other_currencies`` so the gap is visible. Entries whose
  currency cannot be determined count as unknown in the row they sit in (``compute_totals``).
* ``coverage`` and ``complete`` of a row come from :func:`compute_totals`. A row is never complete
  while an entry without an authoritative amount is in it.
* ``LedgerEntry.cost_center`` is ``None`` both when no observation carries one and when two
  disagree; the entry lands in ``unallocated`` and the report says it cannot tell the two apart.
* The scan is capped at ``max_entries``; past it ``truncated`` is true and the figures are partial.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import date
from decimal import Decimal
from typing import Final

from pydantic import BaseModel, ConfigDict

from neurosphere_core.finops.chargeback.modes import (
    BASIS,
    Mode,
    PendingReason,
    counts_in_mode,
    pending_reason,
)
from neurosphere_core.ledger import UNKNOWN_CURRENCY, LedgerEntry, TimeWindow, compute_totals
from neurosphere_core.ledger.models import Money, UtcTime, quantize

__all__ = [
    "DEFAULT_MAX_ENTRIES",
    "UNALLOCATED",
    "UNALLOCATED_NOTE",
    "CostCenterReport",
    "CostCenterRow",
    "PendingInvoice",
    "build_cost_center_report",
]

#: Display key of the row for entries with no usable cost center. Real cost centers are separate
#: rows with ``unallocated=False``, so a cost center literally named this cannot be confused.
UNALLOCATED: Final = "unallocated"
DEFAULT_MAX_ENTRIES: Final = 50_000
UNALLOCATED_NOTE: Final = (
    "No cost center, or the observations of the entry name different cost centers. The ledger "
    "stores one value for both cases, so they cannot be told apart here."
)


class _Frozen(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class CostCenterRow(_Frozen):
    """One cost center (or the unallocated bucket) for one currency."""

    cost_center: str | None
    unallocated: bool
    estimated_amount: Money | None
    estimated_entry_count: int
    invoiced_amount: Money | None
    invoiced_entry_count: int
    entry_count: int
    known_count: int
    unresolved_count: int
    unknown_count: int
    coverage: float | None
    complete: bool
    conflicting_or_missing_count: int | None = None


class PendingInvoice(_Frozen):
    """Chargeback only: entries that are not (yet) chargeable, outside every figure."""

    entry_count: int
    estimated_entry_count: int
    estimated_amount: Money | None
    period_open_count: int
    period_unknown_count: int
    no_amount_count: int


class CostCenterReport(_Frozen):
    mode: Mode
    currency: str
    basis: str
    window_start: UtcTime
    window_end: UtcTime
    rows: list[CostCenterRow]
    totals: CostCenterRow
    #: Share of the known amount that sits in named cost centers; ``None`` when nothing is known.
    allocation_coverage: float | None
    pending_invoice: PendingInvoice | None
    other_currencies: dict[str, int]
    unallocated_note: str = UNALLOCATED_NOTE
    scanned: int
    cap: int
    truncated: bool
    complete: bool


def _bucket(entry: LedgerEntry) -> str:
    """The currency bucket :func:`compute_totals` puts ``entry`` in."""
    if entry.authoritative_amount is not None and entry.authoritative_currency:
        return entry.authoritative_currency
    currencies = {g.currency for g in entry.sources if g.currency is not None}
    return next(iter(currencies)) if len(currencies) == 1 else UNKNOWN_CURRENCY


def _sum_amount(entries: Iterable[LedgerEntry]) -> Decimal | None:
    known = [e.authoritative_amount for e in entries if e.authoritative_amount is not None]
    return quantize(sum(known, Decimal(0))) if known else None


def _row(
    cost_center: str | None,
    entries: Sequence[LedgerEntry],
    currency: str,
    *,
    unallocated: bool,
) -> CostCenterRow:
    totals = compute_totals(entries)
    # A group made only of entries with no determinable currency has just the XXX bucket.
    total = totals.get(currency) or totals.get(UNKNOWN_CURRENCY)
    estimated = [e for e in entries if e.authoritative_kind == "estimated"]
    invoiced = [e for e in entries if e.authoritative_kind == "invoiced"]
    return CostCenterRow(
        cost_center=cost_center,
        unallocated=unallocated,
        estimated_amount=_sum_amount(estimated),
        estimated_entry_count=len(estimated),
        invoiced_amount=_sum_amount(invoiced),
        invoiced_entry_count=len(invoiced),
        entry_count=total.entry_count if total else 0,
        known_count=total.known_count if total else 0,
        unresolved_count=total.unresolved_count if total else 0,
        unknown_count=total.unknown_count if total else 0,
        coverage=total.coverage if total and total.entry_count else None,
        complete=bool(total and total.complete),
        conflicting_or_missing_count=len(entries) if unallocated else None,
    )


def _allocation_coverage(
    named: Sequence[LedgerEntry], every: Sequence[LedgerEntry]
) -> float | None:
    whole = _sum_amount(every)
    if whole is None or whole == 0:
        return None
    part = _sum_amount(named) or Decimal(0)
    return round(float(part / whole), 6)


def build_cost_center_report(
    entries: Iterable[LedgerEntry],
    *,
    customer_id: str,
    domain_ids: frozenset[str],
    mode: Mode,
    currency: str,
    window: TimeWindow,
    today: date,
    max_entries: int = DEFAULT_MAX_ENTRIES,
) -> CostCenterReport:
    if max_entries < 1:
        raise ValueError("max_entries must be positive")
    in_scope = sorted(
        (
            e
            for e in entries
            if e.customer_id == customer_id
            and e.domain_id in domain_ids
            and window.contains(e.occurred_at)
        ),
        key=lambda e: (e.occurred_at, e.id),
    )
    truncated = len(in_scope) > max_entries
    scanned = in_scope[:max_entries]

    other: dict[str, int] = {}
    mine: list[LedgerEntry] = []
    for entry in scanned:
        bucket = _bucket(entry)
        if bucket in (currency, UNKNOWN_CURRENCY):
            mine.append(entry)
        else:
            other[bucket] = other.get(bucket, 0) + 1

    counted = [e for e in mine if counts_in_mode(e, mode, today)]
    pending = [e for e in mine if not counts_in_mode(e, mode, today)]

    groups: dict[str, list[LedgerEntry]] = {}
    unallocated: list[LedgerEntry] = []
    for entry in counted:
        if entry.cost_center is None:
            unallocated.append(entry)
        else:
            groups.setdefault(entry.cost_center, []).append(entry)
    rows = [_row(name, groups[name], currency, unallocated=False) for name in sorted(groups)]
    if unallocated:
        rows.append(_row(None, unallocated, currency, unallocated=True))
    totals = _row(None, counted, currency, unallocated=False).model_copy(
        update={"cost_center": None, "conflicting_or_missing_count": None}
    )
    named = [e for name in sorted(groups) for e in groups[name]]

    return CostCenterReport(
        mode=mode,
        currency=currency,
        basis=BASIS[mode],
        window_start=window.start,
        window_end=window.end,
        rows=rows,
        totals=totals,
        allocation_coverage=_allocation_coverage(named, counted),
        pending_invoice=_pending(pending, today) if mode == "chargeback" else None,
        other_currencies=dict(sorted(other.items())),
        scanned=len(scanned),
        cap=max_entries,
        truncated=truncated,
        # A chargeback figure is not final while entries that may still become chargeable exist.
        complete=(
            totals.complete
            and not truncated
            and not other
            and not (mode == "chargeback" and pending)
        ),
    )


def _pending(entries: Sequence[LedgerEntry], today: date) -> PendingInvoice:
    reasons: dict[PendingReason, int] = {}
    estimated: list[LedgerEntry] = []
    for entry in entries:
        reason = pending_reason(entry, today)
        if reason is None:  # pragma: no cover - callers pass only non-chargeable entries
            continue
        reasons[reason] = reasons.get(reason, 0) + 1
        if reason == "estimated":
            estimated.append(entry)
    return PendingInvoice(
        entry_count=len(entries),
        estimated_entry_count=len(estimated),
        estimated_amount=_sum_amount(estimated),
        period_open_count=reasons.get("period_open", 0),
        period_unknown_count=reasons.get("period_unknown", 0),
        no_amount_count=reasons.get("no_amount", 0),
    )
