"""Showback versus chargeback rules (PRP-134 item 1)."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from neurosphere_core.finops.chargeback import (
    BASIS,
    build_cost_center_report,
    counts_in_mode,
    pending_reason,
    period_closed,
)

from .chargeback_world import CUSTOMER, DOMAIN, TODAY, WINDOW, entry


def _chargeback(entries):  # type: ignore[no-untyped-def]
    return build_cost_center_report(
        entries,
        customer_id=CUSTOMER,
        domain_ids=frozenset({DOMAIN}),
        mode="chargeback",
        currency="USD",
        window=WINDOW,
        today=TODAY,
    )


def test_period_closed_is_strictly_before_today() -> None:
    closed = entry("a", kind="invoiced", period_end=TODAY - timedelta(days=1))
    same_day = entry("b", kind="invoiced", period_end=TODAY)
    unknown = entry("c", kind="invoiced", period_end=None)
    assert period_closed(closed, TODAY)
    assert not period_closed(same_day, TODAY)
    assert not period_closed(unknown, TODAY)


def test_pending_reasons() -> None:
    assert pending_reason(entry("a"), TODAY) == "estimated"
    assert pending_reason(entry("b", kind="invoiced", period_end=TODAY), TODAY) == "period_open"
    assert pending_reason(entry("c", kind="invoiced"), TODAY) == "period_unknown"
    assert pending_reason(entry("d", amount=None, unresolved=True), TODAY) == "no_amount"
    closed = entry("e", kind="invoiced", period_end=date(2026, 10, 31))
    assert pending_reason(closed, TODAY) is None
    assert counts_in_mode(closed, "chargeback", TODAY)
    assert counts_in_mode(entry("f"), "showback", TODAY)


def test_chargeback_counts_only_invoiced_closed_and_reports_pending_apart() -> None:
    entries = [
        entry(
            "a", kind="invoiced", amount="10.00", period_end=date(2026, 10, 31), cost_center="cc-1"
        ),
        entry("b", kind="invoiced", amount="4.00", period_end=TODAY, cost_center="cc-1"),
        entry("c", amount="7.00", cost_center="cc-1"),
        entry("d", amount=None, unresolved=True, cost_center="cc-1"),
        entry("e", kind="invoiced", amount="2.00", cost_center="cc-1"),
    ]
    report = _chargeback(entries)
    assert report.mode == "chargeback" and report.basis == BASIS["chargeback"]
    assert report.totals.invoiced_amount == Decimal("10.00")
    assert report.totals.estimated_amount is None
    assert report.totals.entry_count == 1
    pending = report.pending_invoice
    assert pending is not None and pending.entry_count == 4
    assert pending.estimated_entry_count == 1 and pending.estimated_amount == Decimal("7.00")
    assert (pending.period_open_count, pending.period_unknown_count, pending.no_amount_count) == (
        1,
        1,
        1,
    )
    assert not report.complete  # pending entries may still become chargeable


def test_chargeback_with_nothing_pending_is_complete() -> None:
    report = _chargeback(
        [entry("a", kind="invoiced", period_end=date(2026, 10, 31), cost_center="cc-1")]
    )
    assert report.complete and report.pending_invoice is not None
    assert report.pending_invoice.entry_count == 0


def test_showback_has_no_pending_block() -> None:
    report = build_cost_center_report(
        [entry("a")],
        customer_id=CUSTOMER,
        domain_ids=frozenset({DOMAIN}),
        mode="showback",
        currency="USD",
        window=WINDOW,
        today=TODAY,
    )
    assert report.pending_invoice is None and report.basis == BASIS["showback"]
