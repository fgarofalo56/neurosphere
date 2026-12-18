"""Evaluate one budget against the ledger (PRP-115): spent, percent, crossings, run-rate.

Pure over a ``LedgerReader``; no I/O of its own, no logging, no float arithmetic on money.
Only the budget's currency counts (no conversion, clarification 5); other currencies are counted
and ignored. A known amount with coverage below 1 is a lower bound, never a complete figure.
``tags_filter`` keys other than ``cost_center`` cannot be evaluated because the ledger stores no
tags, so the budget reports ``not_evaluable`` instead of silently dropping the filter.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from decimal import ROUND_HALF_EVEN, Decimal
from typing import Any, Final

from neurosphere_contracts.admin.v1.budget import SpendBudget

from neurosphere_core.finops.budget_eval.periods import period_window
from neurosphere_core.finops.budget_eval.status import (
    LEDGER_HAS_NO_TAGS,
    PROJECTION_LABEL,
    PROJECTION_MIN_DAYS,
    BudgetStatus,
)
from neurosphere_core.ledger.models import UNKNOWN_CURRENCY
from neurosphere_core.ledger.totals import LedgerFilters, LedgerReader

__all__ = ["crossed_thresholds", "evaluate_budget", "ledger_filters"]

_CENT: Final = Decimal("0.01")
_HUNDRED: Final = Decimal(100)
_SECONDS_PER_DAY: Final = 86_400
COST_CENTER_TAG: Final = "cost_center"


def crossed_thresholds(
    thresholds: Sequence[int], spent: Decimal, limit: Decimal
) -> tuple[int, ...]:
    """Thresholds (integer percent) reached by ``spent``; exact decimal comparison."""
    if limit <= 0:
        return ()
    return tuple(t for t in sorted(thresholds) if spent * _HUNDRED >= limit * Decimal(t))


def ledger_filters(budget: SpendBudget, cloud: str | None = None) -> LedgerFilters | None:
    """Filters for the budget, or ``None`` when it names tags the ledger does not hold."""
    cost_center: str | None = None
    if budget.tags_filter is not None:
        tags = {key: value.root for key, value in budget.tags_filter.root.items()}
        if set(tags) - {COST_CENTER_TAG}:
            return None
        cost_center = tags.get(COST_CENTER_TAG)
    return LedgerFilters(cloud=cloud, domain_id=budget.domain_id.root, cost_center=cost_center)


def _money(value: Decimal) -> str:
    return format(value.quantize(_CENT, rounding=ROUND_HALF_EVEN), "f")


async def evaluate_budget(
    budget: SpendBudget,
    ledger: LedgerReader,
    customer_id: str,
    now: datetime,
    *,
    cloud: str | None = None,
) -> BudgetStatus:
    window = period_window(budget.period, now)
    thresholds = tuple(sorted(t.root for t in budget.thresholds_percent))
    base: dict[str, Any] = {
        "budget_id": budget.budget_id.root,
        "domain_id": budget.domain_id.root,
        "period": budget.period,
        "period_start": window.start,
        "period_end": window.end,
        "currency": budget.currency.root,
        "limit": budget.amount.root,
        "thresholds": thresholds,
        "cutoff_threshold": thresholds[-1] if thresholds else None,
    }
    limit = Decimal(budget.amount.root)
    filters = ledger_filters(budget, cloud)
    if filters is None:
        return BudgetStatus(state="not_evaluable", reason=LEDGER_HAS_NO_TAGS, **base)
    if limit <= 0:
        return BudgetStatus(state="not_evaluable", reason="budget_amount_not_positive", **base)

    totals = await ledger.totals(customer_id, window, filters)
    ignored = sum(1 for key in totals if key not in (budget.currency.root, UNKNOWN_CURRENCY))
    own = totals.get(budget.currency.root)
    if own is None or own.amount is None:
        return BudgetStatus(
            state="no_data",
            ignored_currencies=ignored,
            entry_count=0 if own is None else own.entry_count,
            unresolved_count=0 if own is None else own.unresolved_count,
            unknown_count=0 if own is None else own.unknown_count,
            coverage=None if own is None else own.coverage,
            **base,
        )

    spent = Decimal(own.amount)
    crossed = crossed_thresholds(thresholds, spent, limit)
    percent = (spent * _HUNDRED / limit).quantize(_CENT, rounding=ROUND_HALF_EVEN)
    projected, days_of_data = _project(spent, window.start, window.end, now)
    return BudgetStatus(
        state="ok",
        spent=_money(spent),
        lower_bound=own.coverage < 1,
        percent=format(percent, "f"),
        coverage=own.coverage,
        entry_count=own.entry_count,
        unresolved_count=own.unresolved_count,
        unknown_count=own.unknown_count,
        ignored_currencies=ignored,
        crossed=crossed,
        cutoff_crossed=bool(thresholds) and thresholds[-1] in crossed,
        projected=None if projected is None else _money(projected),
        projection_label=None if projected is None else PROJECTION_LABEL,
        projection_days_of_data=days_of_data,
        projected_exceeds_limit=projected is not None and projected > limit,
        **base,
    )


def _project(
    spent: Decimal, start: datetime, end: datetime, now: datetime
) -> tuple[Decimal | None, int]:
    """Linear run-rate to period end, hidden below 7 days of data."""
    elapsed = max((min(now, end) - start).total_seconds(), 0.0)
    days = int(elapsed // _SECONDS_PER_DAY)
    if days < PROJECTION_MIN_DAYS:
        return None, days
    total = Decimal(int((end - start).total_seconds()))
    return spent * total / Decimal(int(elapsed)), days
