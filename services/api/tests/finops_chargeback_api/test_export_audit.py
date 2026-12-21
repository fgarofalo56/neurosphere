"""Chargeback export (PRP-134 item 2): body, hash header, audit record, fail-closed."""

from __future__ import annotations

import csv
import hashlib
import io
import json

import pytest

from finops_chargeback_api.chargeback_api_support import (  # pyright: ignore[reportMissingImports]
    ANALYST,
    FINANCE,
    VIEWER,
    WINDOW_PARAMS,
    ChargebackWorld,
    build,
    cost_path,
    ledger_entry,
)


@pytest.fixture
def cw() -> ChargebackWorld:
    world = build()
    world.add(
        ledger_entry("a", cost_center="=CMD()", amount="2.00"),
        ledger_entry("b", cost_center="cc-200", amount="5.00"),
        ledger_entry("c", amount="1.00"),
    )
    return world


def test_csv_export_matches_the_rows_and_the_header_hash(cw: ChargebackWorld) -> None:
    response = cw.get(ANALYST, cost_path(FINANCE, export=True), **WINDOW_PARAMS)
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/csv")
    assert response.headers["x-content-sha256"] == hashlib.sha256(response.content).hexdigest()
    assert "attachment" in response.headers["content-disposition"]
    rows = list(csv.DictReader(io.StringIO(response.text)))
    shown = cw.get(ANALYST, cost_path(FINANCE), **WINDOW_PARAMS).json()["rows"]
    assert len(rows) == len(shown) == 3
    names = {r["cost_center"] for r in rows}
    assert "'=CMD()" in names and "unallocated" in names  # formula neutralised
    first = rows[0]
    assert first["currency"] == "USD" and first["window_start"].startswith("2026-11-01")
    assert first["generated_at"].startswith("2026-12-01T09:00:00") and first["basis"]


def test_json_export_carries_meta(cw: ChargebackWorld) -> None:
    response = cw.get(ANALYST, cost_path(FINANCE, export=True), format="json", **WINDOW_PARAMS)
    assert response.status_code == 200
    body = json.loads(response.text)
    assert body["meta"]["mode"] == "showback" and len(body["rows"]) == 3
    assert response.headers["x-content-sha256"] == hashlib.sha256(response.content).hexdigest()


def test_every_export_writes_an_audit_record_without_amounts(cw: ChargebackWorld) -> None:
    before = cw.operations().count("finops.chargeback_export")
    response = cw.get(ANALYST, cost_path(FINANCE, export=True), **WINDOW_PARAMS)
    assert response.status_code == 200
    assert cw.operations().count("finops.chargeback_export") == before + 1
    text = cw.record_text()
    for leaked in ("2.00", "5.00", "cc-200", "CMD"):
        assert leaked not in text


def test_the_export_fails_closed_when_the_audit_store_is_missing(cw: ChargebackWorld) -> None:
    cw.world.h.app.state.audit_repository = None
    response = cw.get(ANALYST, cost_path(FINANCE, export=True), **WINDOW_PARAMS)
    assert response.status_code == 503
    assert "cc-200" not in response.text and "x-content-sha256" not in response.headers


def test_a_viewer_cannot_export(cw: ChargebackWorld) -> None:
    response = cw.get(VIEWER, cost_path(FINANCE, export=True), **WINDOW_PARAMS)
    assert response.status_code == 403
    assert "cc-200" not in response.text


def test_bad_format_is_refused(cw: ChargebackWorld) -> None:
    response = cw.get(ANALYST, cost_path(FINANCE, export=True), format="xlsx", **WINDOW_PARAMS)
    assert response.status_code == 422
