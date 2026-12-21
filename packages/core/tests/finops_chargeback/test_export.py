"""CSV and JSON export: same rows, formula neutralising, digest (PRP-134 item 1)."""

from __future__ import annotations

import csv
import hashlib
import io
import json
from datetime import UTC, datetime

from neurosphere_core.finops.chargeback import (
    body_digest,
    build_cost_center_report,
    neutralise_cell,
    render_csv,
    render_json,
)

from .chargeback_world import CUSTOMER, DOMAIN, TODAY, WINDOW, entry

NOW = datetime(2026, 12, 1, 8, 0, tzinfo=UTC)


def _report(entries):  # type: ignore[no-untyped-def]
    return build_cost_center_report(
        entries,
        customer_id=CUSTOMER,
        domain_ids=frozenset({DOMAIN}),
        mode="showback",
        currency="USD",
        window=WINDOW,
        today=TODAY,
    )


def test_neutralise_cell_prefixes_formula_leads() -> None:
    for lead in ("=", "+", "-", "@", "\t", "\r"):
        assert neutralise_cell(lead + "SUM(A1)") == "'" + lead + "SUM(A1)"
    assert neutralise_cell("cc-100") == "cc-100"
    assert neutralise_cell("") == ""


def test_csv_rows_match_report_and_carry_the_context() -> None:
    report = _report(
        [
            entry("a", cost_center="=HYPERLINK(1)", amount="2.50"),
            entry("b", amount="1.00"),
            entry("c", amount=None, unresolved=True, cost_center="cc-9"),
        ]
    )
    body = render_csv(report, NOW)
    rows = list(csv.DictReader(io.StringIO(body)))
    assert len(rows) == len(report.rows) == 3
    by_name = {r["cost_center"]: r for r in rows}
    assert "'=HYPERLINK(1)" in by_name and "unallocated" in by_name
    assert by_name["unallocated"]["unallocated"] == "true"
    assert by_name["cc-9"]["estimated_amount"] == ""  # unknown is empty, not 0
    sample = rows[0]
    assert sample["currency"] == "USD" and sample["mode"] == "showback"
    assert sample["generated_at"].startswith("2026-12-01T08:00:00")
    assert sample["window_start"].startswith("2026-10-01") and sample["basis"].startswith(
        "Showback"
    )


def test_json_export_is_canonical_and_has_meta() -> None:
    report = _report([entry("a", cost_center="cc-1", amount="2.50")])
    body = render_json(report, NOW)
    parsed = json.loads(body)
    assert parsed["meta"]["currency"] == "USD" and parsed["meta"]["mode"] == "showback"
    assert parsed["rows"][0]["estimated_amount"] == "2.500000000000"  # a string, never a float
    assert body == render_json(report, NOW)


def test_digest_is_sha256_of_the_body() -> None:
    body = render_csv(_report([entry("a")]), NOW)
    assert body_digest(body) == hashlib.sha256(body.encode()).hexdigest()
    assert body_digest(body) != body_digest(body + " ")
