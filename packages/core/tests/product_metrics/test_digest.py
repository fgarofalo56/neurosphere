"""Week digest and ISO week helpers (PRP-134 item 3)."""

from __future__ import annotations

import hashlib
from datetime import UTC, date, datetime

from neurosphere_core.product_metrics import (
    full_weeks_before,
    iso_week,
    week_bounds,
    week_digest,
)

PRINCIPAL = "principal-" + "a1b2c3"


def test_iso_week_across_a_year_boundary() -> None:
    assert iso_week(date(2026, 12, 31)) == "2026-W53"
    assert iso_week(date(2027, 1, 1)) == "2026-W53"  # ISO year differs from the calendar year
    assert iso_week(date(2027, 1, 4)) == "2027-W01"
    assert iso_week(date(2024, 12, 30)) == "2025-W01"
    assert iso_week(datetime(2026, 12, 20, 23, 59, tzinfo=UTC)) == "2026-W51"


def test_week_bounds_are_a_half_open_monday_week() -> None:
    start, end = week_bounds("2026-W53")
    assert start == datetime(2026, 12, 28, tzinfo=UTC) and end == datetime(2027, 1, 4, tzinfo=UTC)
    assert iso_week(start) == "2026-W53" and iso_week(end) == "2027-W01"


def test_digest_is_the_documented_sha256_formula() -> None:
    expected = hashlib.sha256(f"cust|2026-W50|{PRINCIPAL}".encode()).hexdigest()
    assert week_digest("cust", "2026-W50", PRINCIPAL) == expected


def test_digest_differs_every_week_and_per_customer() -> None:
    weeks = ["2026-W50", "2026-W51", "2026-W52", "2026-W53", "2027-W01"]
    digests = {week_digest("cust", w, PRINCIPAL) for w in weeks}
    assert len(digests) == len(weeks)  # one person cannot be followed across weeks
    assert week_digest("cust", "2026-W50", PRINCIPAL) != week_digest("other", "2026-W50", PRINCIPAL)
    assert week_digest("cust", "2026-W50", PRINCIPAL) == week_digest("cust", "2026-W50", PRINCIPAL)


def test_digest_does_not_contain_or_expose_the_principal() -> None:
    value = week_digest("cust", "2026-W50", PRINCIPAL)
    assert PRINCIPAL not in value and len(value) == 64


def test_a_salt_changes_every_digest() -> None:
    plain = week_digest("cust", "2026-W50", PRINCIPAL)
    salted = week_digest("cust", "2026-W50", PRINCIPAL, salt="deployment-salt")
    assert plain != salted
    assert salted == week_digest("cust", "2026-W50", PRINCIPAL, salt="deployment-salt")


def test_full_weeks_before_never_includes_the_current_week() -> None:
    sunday = datetime(2026, 12, 20, 22, 0, tzinfo=UTC)  # 2026-W51
    assert full_weeks_before(sunday, 3) == ["2026-W50", "2026-W49", "2026-W48"]
    monday = datetime(2026, 12, 21, 0, 0, tzinfo=UTC)  # 2026-W52
    assert full_weeks_before(monday, 2) == ["2026-W51", "2026-W50"]
    new_year = datetime(2027, 1, 5, tzinfo=UTC)  # 2027-W01
    assert full_weeks_before(new_year, 2) == ["2026-W53", "2026-W52"]
