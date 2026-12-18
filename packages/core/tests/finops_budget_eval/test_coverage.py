"""PRP-115 item 1: coverage honesty (a known amount with gaps is a lower bound)."""

from __future__ import annotations

import pytest
from neurosphere_core.finops.budget_eval import evaluate_budget
from tests.finops_budget_eval.ledger_stub import StubReader, at, budget, total


async def test_unresolved_entries_make_the_spend_a_lower_bound() -> None:
    reader = StubReader({"USD": total("850.00", entries=10, unresolved=3, unknown=0)})
    status = await evaluate_budget(budget(), reader, "cust", at(20))
    assert status.lower_bound is True
    assert status.coverage == pytest.approx(0.7)
    assert status.unresolved_count == 3
    assert status.crossed == (50, 80)


async def test_complete_coverage_is_not_a_lower_bound() -> None:
    status = await evaluate_budget(
        budget(), StubReader({"USD": total("10.00", entries=4, known=4)}), "cust", at(20)
    )
    assert status.lower_bound is False
    assert status.coverage == 1.0


async def test_only_unknown_amounts_is_no_data_with_the_unresolved_count() -> None:
    reader = StubReader({"USD": total(None, entries=5, known=0, unresolved=5)})
    status = await evaluate_budget(budget(), reader, "cust", at(20))
    assert status.state == "no_data"
    assert status.percent is None
    assert status.unresolved_count == 5
    assert status.coverage == 0.0
