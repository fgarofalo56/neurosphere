"""PRP-115 item 1: threshold crossings, projection, decimal money, tags and currency rules."""

from __future__ import annotations

from decimal import Decimal

from neurosphere_core.finops.budget_eval import (
    LEDGER_HAS_NO_TAGS,
    PROJECTION_LABEL,
    crossed_thresholds,
    evaluate_budget,
)
from tests.finops_budget_eval.ledger_stub import StubReader, at, budget, total


async def test_820_of_1000_crosses_50_and_80_not_100() -> None:
    reader = StubReader({"USD": total("820.00")})
    status = await evaluate_budget(budget(), reader, "cust", at(20))
    assert status.state == "ok"
    assert status.crossed == (50, 80)
    assert status.spent == "820.00"
    assert status.percent == "82.00"
    assert status.coverage == 1.0
    assert status.lower_bound is False
    assert status.cutoff_threshold == 100
    assert status.cutoff_crossed is False
    # 20 Oct 00:00 is 19 days into a 31-day month: run-rate 820 * 31 / 19, labelled a projection.
    assert status.projection_label == PROJECTION_LABEL
    assert status.projection_days_of_data == 19
    assert Decimal(status.projected or "0") == Decimal("1337.89")
    assert status.projected_exceeds_limit is True


async def test_money_is_decimal_exact_at_the_boundary() -> None:
    reader = StubReader({"USD": total("800.00")})
    status = await evaluate_budget(budget(), reader, "cust", at(2))
    assert status.crossed == (50, 80)
    just_under = await evaluate_budget(
        budget(), StubReader({"USD": total("799.999999999999")}), "cust", at(2)
    )
    assert just_under.crossed == (50,)


def test_crossed_thresholds_is_exact_and_ignores_a_zero_limit() -> None:
    assert crossed_thresholds([50, 100], Decimal("500"), Decimal("1000")) == (50,)
    assert crossed_thresholds([50, 100], Decimal("1000"), Decimal("1000")) == (50, 100)
    assert crossed_thresholds([50], Decimal("1"), Decimal("0")) == ()


async def test_projection_hidden_below_seven_days_of_data() -> None:
    reader = StubReader({"USD": total("300.00")})
    status = await evaluate_budget(budget(), reader, "cust", at(7))  # 6 days elapsed
    assert status.projected is None
    assert status.projection_label is None
    assert status.projection_days_of_data == 6
    seven = await evaluate_budget(budget(), reader, "cust", at(8))
    assert seven.projected is not None
    assert seven.projection_days_of_data == 7


async def test_cutoff_is_the_highest_threshold() -> None:
    reader = StubReader({"USD": total("1100.00")})
    status = await evaluate_budget(budget(), reader, "cust", at(20))
    assert status.crossed == (50, 80, 100)
    assert status.cutoff_crossed is True
    assert status.percent == "110.00"


async def test_reader_is_scoped_to_the_domain_and_period_window() -> None:
    reader = StubReader({"USD": total("1.00")})
    await evaluate_budget(budget(), reader, "cust-9", at(20), cloud="commercial")
    customer, window, filters = reader.calls[0]
    assert customer == "cust-9"
    assert window.start == at(1)
    assert window.end.month == 11
    assert filters is not None
    assert (filters.domain_id, filters.cloud, filters.cost_center) == (
        "commercial:cust:main:domain:dom-a",
        "commercial",
        None,
    )


async def test_cost_center_only_filter_maps_to_the_ledger_filter() -> None:
    reader = StubReader({"USD": total("10.00")})
    status = await evaluate_budget(
        budget(tags_filter={"cost_center": "CC-4410"}), reader, "cust", at(20)
    )
    assert status.state == "ok"
    assert reader.calls[0][2] is not None
    assert reader.calls[0][2].cost_center == "CC-4410"


async def test_other_tag_keys_are_not_evaluable_and_never_read_the_ledger() -> None:
    reader = StubReader({"USD": total("2000.00")})
    status = await evaluate_budget(
        budget(tags_filter={"cost_center": "CC-1", "team": "x"}), reader, "cust", at(20)
    )
    assert status.state == "not_evaluable"
    assert status.reason == LEDGER_HAS_NO_TAGS
    assert status.crossed == ()
    assert status.spent is None
    assert reader.calls == []


async def test_zero_amount_budget_is_not_evaluable() -> None:
    status = await evaluate_budget(budget(amount="0"), StubReader({}), "cust", at(20))
    assert status.state == "not_evaluable"
    assert status.reason == "budget_amount_not_positive"


async def test_other_currencies_are_ignored_and_counted() -> None:
    reader = StubReader({"EUR": total("5000.00"), "USD": total("100.00")})
    status = await evaluate_budget(budget(), reader, "cust", at(20))
    assert status.spent == "100.00"
    assert status.crossed == ()
    assert status.ignored_currencies == 1


async def test_currency_with_no_entries_is_no_data_not_zero_percent() -> None:
    status = await evaluate_budget(budget(), StubReader({"EUR": total("5.00")}), "cust", at(20))
    assert status.state == "no_data"
    assert status.percent is None
    assert status.spent is None
    assert status.crossed == ()
    assert status.ignored_currencies == 1
    empty = await evaluate_budget(budget(), StubReader({}), "cust", at(20))
    assert empty.state == "no_data"
    assert empty.percent is None
