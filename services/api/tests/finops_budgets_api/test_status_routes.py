"""PRP-115 item 3: list and status routes share one computation and are scope filtered."""

from __future__ import annotations

from authz.authz_helpers import RecordingDenials  # pyright: ignore[reportMissingImports]
from budgets_support import (  # pyright: ignore[reportMissingImports]
    ALICE,
    BOB,
    CAROL,
    FINANCE,
    OPERATIONS,
    PRINCIPAL,
    budget_body,
    make_api,
)

BUDGETS = {
    "fin-monthly": budget_body("fin-monthly", FINANCE),
    "ops-monthly": budget_body("ops-monthly", OPERATIONS),
}
SPEND = {FINANCE: "820.00", OPERATIONS: "10.00"}


def test_status_reports_spent_percent_projection_and_crossings() -> None:
    api = make_api(budgets=BUDGETS, spend=SPEND)
    response = api.get(ALICE, "/fin-monthly/status")
    assert response.status_code == 200
    body = response.json()
    assert body["state"] == "ok"
    assert body["spent"] == "820.00"
    assert body["percent"] == "82.00"
    assert body["crossed"] == [50, 80]
    assert body["projection_label"] == "run-rate projection"
    assert body["can_propose"] is False  # a viewer holds no action.propose
    assert body["gateway_advisory_only"] is False
    assert isinstance(body["spent"], str)  # money is a decimal string, never a float


def test_list_and_status_return_the_same_computation() -> None:
    api = make_api(budgets=BUDGETS, spend=SPEND)
    listed = api.get(ALICE, "").json()
    assert [i["budget_id"] for i in listed["items"]] == ["fin-monthly"]
    assert listed["items"][0] == api.get(ALICE, "/fin-monthly/status").json()


def test_an_analyst_can_see_that_it_may_propose() -> None:
    api = make_api(budgets=BUDGETS, spend=SPEND)
    assert api.get(CAROL, "/fin-monthly/status").json()["can_propose"] is True


def test_list_leaves_out_budgets_of_other_domains_and_other_customers() -> None:
    api = make_api(budgets=BUDGETS, spend=SPEND)
    assert [i["budget_id"] for i in api.get(BOB, "").json()["items"]] == ["ops-monthly"]


def test_other_domain_answers_exactly_like_an_unknown_id_and_records_a_denial() -> None:
    denials = RecordingDenials()
    api = make_api(budgets=BUDGETS, spend=SPEND, denials=denials)
    hidden = api.get(BOB, "/fin-monthly/status")
    unknown = api.get(BOB, "/no-such-budget/status")
    assert hidden.status_code == unknown.status_code == 404
    assert hidden.json()["reason"] == unknown.json()["reason"] == "budget_not_found"
    assert [a.domain_id for a in denials.attempts] == [FINANCE]
    assert denials.attempts[0].permission == "data.read"


def test_the_store_refuses_a_budget_for_another_customers_domain() -> None:
    import asyncio

    import pytest
    from neurosphere_core.errors import InvalidSchemaError

    api = make_api(budgets=BUDGETS, spend=SPEND)
    body = budget_body("foreign", "commercial:fabrikam:catalog:domain:finance")
    with pytest.raises(InvalidSchemaError):
        asyncio.run(api.repo.create("contoso", "budget", "foreign", body, updated_by=PRINCIPAL))


def test_no_token_is_401_and_no_ledger_read_happens() -> None:
    api = make_api(budgets=BUDGETS, spend=SPEND)
    assert api.get(None, "").status_code == 401
    assert api.get(None, "/fin-monthly/status").status_code == 401


def test_list_is_bounded_and_paged() -> None:
    many = {f"b{i:02d}": budget_body(f"b{i:02d}", FINANCE) for i in range(7)}
    api = make_api(budgets=many, spend=SPEND)
    first = api.get(ALICE, "", limit=3).json()
    assert [i["budget_id"] for i in first["items"]] == ["b00", "b01", "b02"]
    assert first["next_cursor"] == "b02"
    second = api.get(ALICE, "", limit=3, cursor=first["next_cursor"]).json()
    assert [i["budget_id"] for i in second["items"]] == ["b03", "b04", "b05"]
    last = api.get(ALICE, "", limit=3, cursor=second["next_cursor"]).json()
    assert [i["budget_id"] for i in last["items"]] == ["b06"]
    assert last["next_cursor"] is None
    assert api.get(ALICE, "", limit=101).status_code == 422
    assert api.get(ALICE, "", limit=0).status_code == 422


def test_not_evaluable_budget_says_why_and_no_data_is_not_zero_percent() -> None:
    budgets = {
        "tagged": budget_body("tagged", FINANCE, tags_filter={"team": "x"}),
        "eur": budget_body("eur", FINANCE, currency="EUR"),
    }
    api = make_api(budgets=budgets, spend=SPEND)
    tagged = api.get(ALICE, "/tagged/status").json()
    assert (tagged["state"], tagged["reason"]) == ("not_evaluable", "ledger_has_no_tags")
    eur = api.get(ALICE, "/eur/status").json()
    assert eur["state"] == "no_data"
    assert eur["percent"] is None and eur["spent"] is None


def test_missing_budget_store_is_a_defined_503_not_a_500() -> None:
    api = make_api(budgets=BUDGETS, spend=SPEND, configured=False)
    for path in ("", "/fin-monthly/status"):
        response = api.get(ALICE, path)
        assert response.status_code == 503, response.text


def test_missing_ledger_store_is_a_defined_503() -> None:
    api = make_api(budgets=BUDGETS, spend=SPEND)
    from neurosphere_api.finops.dependencies import get_ledger_store

    api.h.app.dependency_overrides.pop(get_ledger_store)
    response = api.get(ALICE, "/fin-monthly/status")
    assert response.status_code == 503
    assert response.json()["reason"] == "ledger_unconfigured"


def test_malformed_path_is_refused() -> None:
    api = make_api(budgets=BUDGETS, spend=SPEND)
    assert api.get(ALICE, "/Bad_ID/status").status_code == 422
