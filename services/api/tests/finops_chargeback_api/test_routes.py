"""``/api/v1/finops/chargeback`` read route (PRP-134 item 2): rows, modes, scope, denials."""

from __future__ import annotations

from datetime import date

import pytest

from finops_chargeback_api.chargeback_api_support import (  # pyright: ignore[reportMissingImports]
    ADMIN,
    ANALYST,
    AUDITOR,
    EXPIRED,
    FINANCE,
    GHOST_DOMAIN,
    NOBODY,
    OPERATIONS,
    OUTSIDER,
    VIEWER,
    WINDOW_PARAMS,
    ChargebackWorld,
    build,
    cost_path,
    ledger_entry,
)


@pytest.fixture
def cw() -> ChargebackWorld:
    return build()


def _seed(cw: ChargebackWorld) -> None:
    cw.add(
        ledger_entry("a", cost_center="cc-100", amount="2.00"),
        ledger_entry(
            "b", cost_center="cc-100", amount="3.00", kind="invoiced", period_end=date(2026, 11, 30)
        ),
        ledger_entry("c", cost_center="cc-200", amount="5.00"),
        ledger_entry("d", amount="1.00"),
        ledger_entry("x", cost_center="cc-secret", amount="900.00", domain=OPERATIONS),
        ledger_entry("y", amount="800.00", domain=OPERATIONS),
        ledger_entry("z", cost_center="cc-100", amount="700.00", customer="fabrikam"),
    )


def test_showback_rows_for_the_readable_domain(cw: ChargebackWorld) -> None:
    _seed(cw)
    response = cw.get(VIEWER, cost_path(FINANCE), **WINDOW_PARAMS)
    assert response.status_code == 200, response.text
    body = response.json()
    rows = {r["cost_center"]: r for r in body["rows"]}
    assert set(rows) == {"cc-100", "cc-200", None}
    assert rows["cc-100"]["estimated_amount"] == "2.000000000000"
    assert rows["cc-100"]["invoiced_amount"] == "3.000000000000"
    assert rows[None]["unallocated"] is True and rows[None]["conflicting_or_missing_count"] == 1
    assert body["mode"] == "showback" and body["currency"] == "USD"
    assert body["basis"].startswith("Showback")
    assert body["allocation_coverage"] == round(10 / 11, 6)
    assert body["totals"]["entry_count"] == 4 and body["domain_id"] == FINANCE
    assert body["truncated"] is False and body["pending_invoice"] is None
    assert body["agents"]["available"] is False and body["agents"]["rows"] == []


def test_out_of_scope_cost_never_appears_in_any_figure(cw: ChargebackWorld) -> None:
    _seed(cw)
    text = cw.get(VIEWER, cost_path(FINANCE), **WINDOW_PARAMS).text
    for leaked in ("cc-secret", "900.0", "800.0", "700.0"):
        assert leaked not in text


def test_chargeback_mode_counts_closed_invoiced_only(cw: ChargebackWorld) -> None:
    _seed(cw)
    body = cw.get(VIEWER, cost_path(FINANCE), mode="chargeback", **WINDOW_PARAMS).json()
    assert body["basis"].startswith("Chargeback")
    assert body["totals"]["invoiced_amount"] == "3.000000000000"
    assert body["totals"]["estimated_amount"] is None and body["totals"]["entry_count"] == 1
    assert body["pending_invoice"]["entry_count"] == 3
    assert body["pending_invoice"]["estimated_entry_count"] == 3
    assert body["complete"] is False


def test_unknown_amounts_are_null_and_never_complete(cw: ChargebackWorld) -> None:
    cw.add(ledger_entry("u", cost_center="cc-1", amount=None))
    body = cw.get(VIEWER, cost_path(FINANCE), **WINDOW_PARAMS).json()
    assert body["allocation_coverage"] is None
    row = body["rows"][0]
    assert row["estimated_amount"] is None and row["complete"] is False
    assert row["unresolved_count"] == 1 and body["complete"] is False


def test_other_currency_is_reported_not_mixed(cw: ChargebackWorld) -> None:
    cw.add(ledger_entry("a", amount="1.00"), ledger_entry("e", amount="9.00", currency="EUR"))
    body = cw.get(VIEWER, cost_path(FINANCE), **WINDOW_PARAMS).json()
    assert body["totals"]["estimated_amount"] == "1.000000000000"
    assert body["other_currencies"] == {"EUR": 1}
    eur = cw.get(VIEWER, cost_path(FINANCE), currency="EUR", **WINDOW_PARAMS).json()
    assert eur["totals"]["estimated_amount"] == "9.000000000000"


def test_window_rules(cw: ChargebackWorld) -> None:
    _seed(cw)
    too_long = cw.get(VIEWER, cost_path(FINANCE), **{"from": "2025-01-01", "to": "2026-11-30"})
    assert too_long.status_code == 422
    backwards = cw.get(VIEWER, cost_path(FINANCE), **{"from": "2026-11-30", "to": "2026-11-01"})
    assert backwards.status_code == 422
    assert cw.get(VIEWER, cost_path(FINANCE), currency="usd").status_code == 422
    assert cw.get(VIEWER, cost_path(FINANCE), mode="invoice").status_code == 422


def test_scan_cap_is_loud(cw: ChargebackWorld, monkeypatch: pytest.MonkeyPatch) -> None:
    cw.add(*(ledger_entry(f"n{i}", cost_center="cc-1") for i in range(5)))
    monkeypatch.setenv("NS_CHARGEBACK_MAX_ENTRIES", "3")
    body = cw.get(VIEWER, cost_path(FINANCE), **WINDOW_PARAMS).json()
    assert body["truncated"] is True and body["cap"] == 3 and body["scanned"] == 3
    assert body["complete"] is False


def test_a_customer_query_parameter_is_ignored(cw: ChargebackWorld) -> None:
    _seed(cw)
    body = cw.get(VIEWER, cost_path(FINANCE), customer_id="fabrikam", **WINDOW_PARAMS).json()
    assert body["totals"]["entry_count"] == 4


@pytest.mark.parametrize("who", [OUTSIDER, AUDITOR, NOBODY, EXPIRED, None])
def test_readers_without_data_read_on_the_domain_get_403(
    cw: ChargebackWorld, who: str | None
) -> None:
    _seed(cw)
    cw.world.h.clock.now += 30 if who == EXPIRED else 0
    response = cw.get(who, cost_path(FINANCE), **WINDOW_PARAMS)
    assert response.status_code == (401 if who is None else 403), response.text
    assert "cc-100" not in response.text


def test_unknown_and_unreadable_domains_answer_the_same(cw: ChargebackWorld) -> None:
    _seed(cw)
    ops = cw.get(VIEWER, cost_path(OPERATIONS), **WINDOW_PARAMS)
    ghost = cw.get(VIEWER, cost_path(GHOST_DOMAIN), **WINDOW_PARAMS)
    assert ops.status_code == ghost.status_code == 403
    strip = {
        k: v for k, v in ops.json().items() if k not in ("detail", "instance", "correlation_id")
    }
    assert strip == {
        k: v for k, v in ghost.json().items() if k not in ("detail", "instance", "correlation_id")
    }


def test_admin_without_data_read_scope_of_this_domain_is_still_scoped(cw: ChargebackWorld) -> None:
    _seed(cw)
    assert cw.get(ADMIN, cost_path(FINANCE), **WINDOW_PARAMS).status_code == 200
    assert cw.get(ADMIN, cost_path(OPERATIONS), **WINDOW_PARAMS).status_code == 403


def test_allowed_reads_are_audited(cw: ChargebackWorld) -> None:
    _seed(cw)
    assert cw.get(VIEWER, cost_path(FINANCE), **WINDOW_PARAMS).status_code == 200
    assert "finops.chargeback_read" in cw.operations()
    # No amount reaches the audit record.
    assert "2.00" not in cw.record_text() and "cc-100" not in cw.record_text()


def test_the_export_route_needs_data_export(cw: ChargebackWorld) -> None:
    _seed(cw)
    assert cw.get(VIEWER, cost_path(FINANCE, export=True), **WINDOW_PARAMS).status_code == 403
    assert cw.get(ANALYST, cost_path(FINANCE, export=True), **WINDOW_PARAMS).status_code == 200
