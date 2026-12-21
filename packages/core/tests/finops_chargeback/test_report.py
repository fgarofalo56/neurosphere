"""Grouping, coverage, conflicts, scope, currency and the cap (PRP-134 item 1)."""

from __future__ import annotations

import random
from decimal import Decimal

from neurosphere_core.finops.chargeback import UNALLOCATED, build_cost_center_report
from neurosphere_core.ledger import compute_totals

from .chargeback_world import (
    CUSTOMER,
    DOMAIN,
    OTHER_DOMAIN,
    TODAY,
    WINDOW,
    entry,
)


def _report(entries, **kw):  # type: ignore[no-untyped-def]
    args = {
        "customer_id": CUSTOMER,
        "domain_ids": frozenset({DOMAIN}),
        "mode": "showback",
        "currency": "USD",
        "window": WINDOW,
        "today": TODAY,
    }
    args.update(kw)
    return build_cost_center_report(entries, **args)


def test_rows_group_by_cost_center_with_unallocated_row() -> None:
    entries = [
        entry("a", cost_center="cc-100", amount="2.00"),
        entry("b", cost_center="cc-100", amount="3.00", kind="invoiced"),
        entry("c", cost_center="cc-200", amount="5.00"),
        entry("d", amount="1.00"),
    ]
    report = _report(entries)
    by_name = {r.cost_center: r for r in report.rows}
    assert set(by_name) == {"cc-100", "cc-200", None}
    cc100 = by_name["cc-100"]
    assert cc100.estimated_amount == Decimal("2.00")
    assert cc100.invoiced_amount == Decimal("3.00")
    assert (cc100.entry_count, cc100.known_count) == (2, 2)
    assert by_name[None].unallocated and by_name[None].conflicting_or_missing_count == 1
    assert report.rows[-1].unallocated
    # 11 known in total, 10 in named centers.
    assert report.allocation_coverage == round(10 / 11, 6)
    assert UNALLOCATED == "unallocated"


def test_coverage_is_null_not_zero_when_nothing_is_known() -> None:
    report = _report([entry("a", amount=None, unresolved=True, cost_center="cc-1")])
    assert report.allocation_coverage is None
    assert report.rows[0].estimated_amount is None
    assert report.rows[0].unresolved_count == 1
    assert not report.rows[0].complete and not report.complete
    assert _report([]).allocation_coverage is None


def test_known_zero_amount_is_zero_not_unknown() -> None:
    row = _report([entry("a", amount="0.00", cost_center="cc-1")]).rows[0]
    assert row.estimated_amount == Decimal("0")
    assert row.complete


def test_disagreeing_observations_land_in_unallocated() -> None:
    from neurosphere_core.ledger import Observation
    from neurosphere_core.ledger.fold import fold_entry

    one = entry("x", cost_center="cc-1").observations[0]
    two = Observation.model_validate(
        {**one.model_dump(), "doc_id": "b" * 64, "cost_center": "cc-2"}
    )
    folded = fold_entry(CUSTOMER, "req-x", "model_inference", [one, two])
    assert folded.cost_center is None
    row = _report([folded]).rows[0]
    assert row.unallocated and row.conflicting_or_missing_count == 1


def test_unknown_amounts_keep_the_row_incomplete() -> None:
    report = _report(
        [
            entry("a", cost_center="cc-1"),
            entry("b", amount=None, unresolved=True, cost_center="cc-1"),
        ]
    )
    row = report.rows[0]
    assert (row.entry_count, row.known_count, row.unresolved_count) == (2, 1, 1)
    assert row.coverage == 0.5 and not row.complete and not report.complete


def test_scope_excludes_other_domains_and_customers_everywhere() -> None:
    entries = [
        entry("a", cost_center="cc-1", amount="1.00"),
        entry("b", cost_center="cc-secret", amount="99.00", domain=OTHER_DOMAIN),
        entry("c", amount="50.00", domain=OTHER_DOMAIN),
        entry("d", cost_center="cc-1", amount="70.00", customer="cust-other"),
    ]
    report = _report(entries)
    dump = report.model_dump_json()
    assert "cc-secret" not in dump
    assert [r.cost_center for r in report.rows] == ["cc-1"]
    assert report.totals.estimated_amount == Decimal("1.00")
    assert report.totals.entry_count == 1 and report.scanned == 1
    assert report.allocation_coverage == 1.0


def test_window_is_half_open() -> None:
    inside = entry("a", at=WINDOW.start)
    outside = entry("b", at=WINDOW.end)
    assert _report([inside, outside]).totals.entry_count == 1


def test_other_currency_is_counted_not_mixed() -> None:
    report = _report([entry("a", amount="4.00"), entry("b", amount="9.00", currency="EUR")])
    assert report.totals.estimated_amount == Decimal("4.00")
    assert report.other_currencies == {"EUR": 1}
    assert not report.complete


def test_entry_without_currency_counts_as_unknown_in_the_row() -> None:
    row = _report(
        [entry("a", cost_center="cc-1"), entry("b", amount=None, currency=None, cost_center="cc-1")]
    ).rows[0]
    assert row.entry_count == 2 and row.known_count == 1 and not row.complete


def test_cap_truncates_loudly() -> None:
    entries = [entry(str(i), cost_center="cc-1") for i in range(5)]
    report = _report(entries, max_entries=3)
    assert report.truncated and report.scanned == 3 and report.cap == 3
    assert report.totals.entry_count == 3 and not report.complete


def test_rows_reconcile_with_totals_and_with_compute_totals() -> None:
    rng = random.Random(134)  # noqa: S311 - seeded test data
    entries = []
    for i in range(60):
        entries.append(
            entry(
                f"r{i}",
                amount=f"{rng.randint(1, 900)}.{rng.randint(0, 99):02d}",
                kind=rng.choice(["estimated", "invoiced"]),
                cost_center=rng.choice(["cc-1", "cc-2", "cc-3", None]),
                period_end=None,
            )
        )
    report = _report(entries)
    est = sum((r.estimated_amount or 0 for r in report.rows), Decimal(0))
    inv = sum((r.invoiced_amount or 0 for r in report.rows), Decimal(0))
    assert est == report.totals.estimated_amount
    assert inv == report.totals.invoiced_amount
    assert sum(r.entry_count for r in report.rows) == report.totals.entry_count
    whole = compute_totals(entries)["USD"]
    assert report.totals.entry_count == whole.entry_count
    assert report.totals.known_count == whole.known_count
