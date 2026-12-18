"""Fixtures for the budget evaluation tests: a fake ``LedgerReader`` and a budget builder."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from neurosphere_contracts.admin.v1.budget import SpendBudget
from neurosphere_core.ledger.models import LedgerEntry
from neurosphere_core.ledger.totals import CurrencyTotal, LedgerFilters, TimeWindow


class StubReader:
    """Returns canned totals and records every call."""

    def __init__(self, totals: dict[str, CurrencyTotal]) -> None:
        self.totals_by_currency = totals
        self.calls: list[tuple[str, TimeWindow, LedgerFilters | None]] = []

    async def totals(
        self, customer_id: str, window: TimeWindow, filters: LedgerFilters | None = None
    ) -> dict[str, CurrencyTotal]:
        self.calls.append((customer_id, window, filters))
        return self.totals_by_currency

    async def get_entry(
        self, customer_id: str, request_id: str, cost_category: str
    ) -> LedgerEntry | None:
        return None


def total(
    amount: str | None,
    *,
    entries: int = 10,
    known: int | None = None,
    unresolved: int = 0,
    unknown: int = 0,
) -> CurrencyTotal:
    known_count = (entries - unresolved - unknown) if known is None else known
    return CurrencyTotal(
        amount=None if amount is None else Decimal(amount),
        coverage=known_count / entries,
        entry_count=entries,
        known_count=known_count,
        unresolved_count=unresolved,
        unknown_count=unknown,
    )


def budget(**overrides: Any) -> SpendBudget:
    body: dict[str, Any] = {
        "schema_version": "1.0.0",
        "budget_id": "bud-1",
        "domain_id": "commercial:cust:main:domain:dom-a",
        "period": "monthly",
        "amount": "1000",
        "currency": "USD",
        "thresholds_percent": [50, 80, 100],
    }
    body.update(overrides)
    return SpendBudget.model_validate(body)


def at(day: int, hour: int = 0) -> datetime:
    return datetime(2026, 10, day, hour, tzinfo=UTC)
