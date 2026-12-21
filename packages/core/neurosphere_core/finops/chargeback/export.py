"""CSV and JSON export of a cost-center report (PRP-134 item 1).

Both formats carry the same rows plus the window, the basis, the currency and ``generated_at`` on
every row (CSV) or in ``meta`` (JSON). The SHA-256 of the exact body bytes is returned by
:func:`body_digest` for the response header and the audit record; it cannot sit inside the body
it covers.

A text cell that a spreadsheet could read as a formula (leading ``=``, ``+``, ``-``, ``@``, tab or
carriage return) is prefixed with an apostrophe by :func:`neutralise_cell`. Amount cells are plain
decimal strings from ``Decimal`` and are written as they are; they are never text a user chose.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
from datetime import datetime
from decimal import Decimal
from typing import Final

from neurosphere_core.finops.chargeback.report import UNALLOCATED, CostCenterReport, CostCenterRow
from neurosphere_core.ledger.models import format_time

__all__ = [
    "CSV_COLUMNS",
    "body_digest",
    "neutralise_cell",
    "render_csv",
    "render_json",
]

_FORMULA_LEADS: Final = ("=", "+", "-", "@", "\t", "\r")

CSV_COLUMNS: Final = (
    "cost_center",
    "unallocated",
    "mode",
    "currency",
    "estimated_amount",
    "estimated_entry_count",
    "invoiced_amount",
    "invoiced_entry_count",
    "entry_count",
    "known_count",
    "unresolved_count",
    "unknown_count",
    "coverage",
    "complete",
    "window_start",
    "window_end",
    "generated_at",
    "basis",
    # Report-level state on every row (review fix): a capped scan, entries in other currencies
    # or entries not yet chargeable must be visible in the file itself, so a CSV is never a
    # silent partial. ``complete`` above is per row; ``report_complete`` is the whole report's.
    "report_complete",
    "truncated",
    "cap",
    "scanned",
    "allocation_coverage",
    "pending_invoice_entry_count",
    "other_currency_entry_count",
)


def neutralise_cell(value: str) -> str:
    """Prefix a text cell that starts like a formula so spreadsheets show it as text."""
    return "'" + value if value.startswith(_FORMULA_LEADS) else value


def _opt(value: object) -> str:
    return "" if value is None else str(value)


def _money(value: Decimal | None) -> str:
    """Unknown is an empty cell, never 0; a known zero is written as zero."""
    return "" if value is None else format(value, "f")


def _row_cells(report: CostCenterReport, row: CostCenterRow, generated_at: str) -> list[str]:
    name = UNALLOCATED if row.unallocated else (row.cost_center or "")
    return [
        neutralise_cell(name),
        "true" if row.unallocated else "false",
        report.mode,
        report.currency,
        _money(row.estimated_amount),
        str(row.estimated_entry_count),
        _money(row.invoiced_amount),
        str(row.invoiced_entry_count),
        str(row.entry_count),
        str(row.known_count),
        str(row.unresolved_count),
        str(row.unknown_count),
        _opt(row.coverage),
        "true" if row.complete else "false",
        format_time(report.window_start),
        format_time(report.window_end),
        generated_at,
        neutralise_cell(report.basis),
        "true" if report.complete else "false",
        "true" if report.truncated else "false",
        str(report.cap),
        str(report.scanned),
        _opt(report.allocation_coverage),
        # Empty in showback (no pending concept), a count (possibly 0) in chargeback.
        "" if report.pending_invoice is None else str(report.pending_invoice.entry_count),
        str(sum(report.other_currencies.values())),
    ]


def render_csv(report: CostCenterReport, generated_at: datetime) -> str:
    stamp = format_time(generated_at)
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(CSV_COLUMNS)
    for row in report.rows:
        writer.writerow(_row_cells(report, row, stamp))
    return out.getvalue()


def render_json(report: CostCenterReport, generated_at: datetime) -> str:
    """Canonical JSON: sorted keys, no whitespace, amounts as strings."""
    payload = report.model_dump(mode="json")
    payload["meta"] = {
        "generated_at": format_time(generated_at),
        "window_start": payload["window_start"],
        "window_end": payload["window_end"],
        "currency": report.currency,
        "mode": report.mode,
        "basis": report.basis,
    }
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def body_digest(body: str) -> str:
    return hashlib.sha256(body.encode("utf-8")).hexdigest()
