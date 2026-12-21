"""Measurement blocks: statuses, suppression, no verdicts (PRP-134 items 3 and 5)."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import pytest
from neurosphere_core.product_metrics import (
    MeasurementBlock,
    TurnStats,
    acceptance_block,
    answer_time_block,
    min_group,
    suppressed,
    weekly_active_block,
)
from neurosphere_core.product_metrics.store import summarise_turns

START = datetime(2026, 11, 1, tzinfo=UTC)
END = datetime(2026, 12, 1, tzinfo=UTC)


def test_min_group_default_floor_and_bad_values(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NS_METRICS_MIN_GROUP", raising=False)
    assert min_group() == 3
    monkeypatch.setenv("NS_METRICS_MIN_GROUP", "5")
    assert min_group() == 5
    for bad in ("1", "0", "-4", "many", ""):
        monkeypatch.setenv("NS_METRICS_MIN_GROUP", bad)
        assert min_group() == 3  # never lower than a group of two, never an error


@pytest.mark.parametrize(("users", "hidden"), [(0, True), (1, True), (2, True), (3, False)])
def test_weekly_active_is_withheld_below_the_group_size(users: int, hidden: bool) -> None:
    block = weekly_active_block(
        weeks=[("2026-W50", users), ("2026-W49", users)],
        principals=40,
        group=3,
        data_origin="real",
    )
    assert suppressed(users, 3) is hidden
    if hidden:
        assert block.status == "insufficient_data" and block.reason == "group_below_minimum"
        assert block.numerator is None and block.value is None
        assert all(w.active_users is None and w.suppressed for w in block.weeks)
        assert block.denominator is None
    else:
        assert block.status == "measured" and block.numerator == 3
        assert block.denominator == 40 and block.value == 3 / 40


def test_weekly_active_unavailable_cases() -> None:
    assert (
        weekly_active_block(weeks=[], principals=10, group=3, data_origin="real").status
        == "unavailable"
    )
    block = weekly_active_block(
        weeks=[("2026-W50", 9)], principals=None, group=3, data_origin="real"
    )
    assert block.status == "unavailable" and block.reason == "policy_store_unavailable"
    zero = weekly_active_block(weeks=[("2026-W50", 9)], principals=0, group=3, data_origin="real")
    assert zero.value is None  # no denominator gives no ratio, not zero


def test_acceptance_value_is_null_not_zero_without_answers() -> None:
    empty = acceptance_block(
        accepts=0, rejects=0, window_start=START, window_end=END, data_origin="real"
    )
    assert empty.value is None and empty.denominator == 0 and empty.numerator == 0
    some = acceptance_block(
        accepts=3, rejects=1, window_start=START, window_end=END, data_origin="synthetic"
    )
    assert (
        some.value == 0.75
        and some.denominator == 4
        and some.source == "recommendations.match_metrics"
    )
    assert some.data_origin == "synthetic" and some.target.startswith("Target (original PRD)")


def _stats(n: int, **outcomes: int) -> TurnStats:
    rows = [("done", 100 + i) for i in range(n - sum(outcomes.values()))]
    for outcome, count in outcomes.items():
        rows += [(outcome, 900)] * count
    return summarise_turns(rows)


def test_answer_time_withholds_small_weeks_and_folds_small_outcome_groups() -> None:
    block = answer_time_block(
        weeks=[("2026-W50", _stats(20, error=1, denied=2)), ("2026-W49", _stats(2))],
        group=3,
        data_origin="real",
    )
    latest, older = block.weeks
    assert block.status == "measured" and latest.sample_count == 20
    assert latest.outcomes == {"done": 17, "other": 3}  # error(1)+denied(2) folded together
    assert older.suppressed and older.median_ms is None and older.outcomes is None
    assert block.comparison is not None
    assert (block.comparison.status, block.comparison.reason) == ("not_measurable", "no_baseline")
    thin = answer_time_block(weeks=[("2026-W50", _stats(1))], group=3, data_origin="real")
    assert thin.status == "insufficient_data"


def test_no_block_grades_the_number() -> None:
    blocks: list[MeasurementBlock] = [
        acceptance_block(
            accepts=1, rejects=0, window_start=START, window_end=END, data_origin="real"
        ),
        weekly_active_block(weeks=[("2026-W50", 9)], principals=10, group=3, data_origin="real"),
        answer_time_block(weeks=[("2026-W50", _stats(9))], group=3, data_origin="real"),
    ]
    text = json.dumps([b.model_dump(mode="json") for b in blocks]).lower()
    for banned in ("healthy", "on track", "passed", "failed", "pass", "met the", "goal met"):
        assert banned not in text
    assert not any({"pass", "ok", "healthy", "met"} & set(b.model_dump()) for b in blocks)
    assert all("original prd" in b.target.lower() and "target" in b.target.lower() for b in blocks)
