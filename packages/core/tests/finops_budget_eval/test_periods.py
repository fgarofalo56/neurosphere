"""PRP-115 item 1: calendar UTC period windows."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone

import pytest
from neurosphere_core.finops.budget_eval import period_window


def _utc(y: int, m: int, d: int = 1, h: int = 0) -> datetime:
    return datetime(y, m, d, h, tzinfo=UTC)


def test_monthly_window() -> None:
    w = period_window("monthly", _utc(2026, 10, 17, 9))
    assert (w.start, w.end) == (_utc(2026, 10), _utc(2026, 11))


def test_monthly_december_rolls_the_year() -> None:
    w = period_window("monthly", _utc(2026, 12, 31, 23))
    assert (w.start, w.end) == (_utc(2026, 12), _utc(2027, 1))


@pytest.mark.parametrize(
    ("month", "start", "end"),
    [
        (1, (2026, 1), (2026, 4)),
        (5, (2026, 4), (2026, 7)),
        (9, (2026, 7), (2026, 10)),
        (12, (2026, 10), (2027, 1)),
    ],
)
def test_quarterly_window(month: int, start: tuple[int, int], end: tuple[int, int]) -> None:
    w = period_window("quarterly", _utc(2026, month, 15))
    assert (w.start, w.end) == (_utc(*start), _utc(*end))


def test_annual_window() -> None:
    w = period_window("annual", _utc(2026, 6, 1))
    assert (w.start, w.end) == (_utc(2026, 1), _utc(2027, 1))


def test_boundary_instant_belongs_to_the_new_period() -> None:
    assert period_window("monthly", _utc(2026, 11)).start == _utc(2026, 11)
    before = _utc(2026, 11) - timedelta(microseconds=1)
    assert period_window("monthly", before).start == _utc(2026, 10)


def test_non_utc_input_is_converted() -> None:
    # 22:00 at UTC-5 on 31 Oct is 03:00 UTC on 1 Nov.
    late = datetime(2026, 10, 31, 22, tzinfo=timezone(timedelta(hours=-5)))
    assert period_window("monthly", late).start == _utc(2026, 11)


def test_naive_and_unknown_are_refused() -> None:
    with pytest.raises(ValueError):
        period_window("monthly", datetime(2026, 1, 1))
    with pytest.raises(ValueError):
        period_window("weekly", _utc(2026, 1))
