"""Cost figures say when the price list behind them is synthetic."""

from datetime import date
from typing import Any

from neurosphere_core.aggregates import PriceVersionRef
from neurosphere_core.pricing import InMemoryPriceSnapshotStore, PriceSnapshot, build_snapshot

from neurosphere_api.dashboards.dependencies import get_price_snapshot_store
from neurosphere_api.dashboards.tests.support import (
    FINANCE,
    VIEWER_FINANCE,
    Api,
    cost_point,
    make_api,
)

MADE_UP = PriceVersionRef(id="pv-made-up", effective_date=date(2026, 9, 1))
LISTED = PriceVersionRef(id="pv-listed", effective_date=date(2026, 10, 1))


def snapshot(snapshot_id: str, *, synthetic: bool) -> PriceSnapshot:
    return build_snapshot(
        snapshot_id=snapshot_id,
        source="provider_price_sheet",
        source_url="https://example.test/prices",
        retrieval_date=date(2026, 9, 1),
        effective_date=date(2026, 9, 1),
        currency="USD",
        clouds=("commercial",),
        rows=(),
        synthetic=synthetic,
    )


def _body(api: Api) -> Any:
    response = api.get(VIEWER_FINANCE, FINANCE, "cost")
    assert response.status_code == 200
    return response.json()


def _with_store(api: Api, store: object) -> None:
    api.h.app.dependency_overrides[get_price_snapshot_store] = lambda: store


def test_totals_and_points_priced_from_a_synthetic_list_are_marked() -> None:
    api = make_api()
    _with_store(
        api,
        InMemoryPriceSnapshotStore(
            [snapshot("pv-made-up", synthetic=True), snapshot("pv-listed", synthetic=False)]
        ),
    )
    api.seed(
        cost_point(FINANCE, 2, "1", versions=(MADE_UP,)),
        cost_point(FINANCE, 1, "2", versions=(LISTED,)),
    )
    body = _body(api)
    assert {v["id"]: v["synthetic"] for v in body["price_versions"]} == {
        "pv-made-up": True,
        "pv-listed": False,
    }
    series = body["series"][0]
    assert [p["value"]["synthetic_prices"] for p in series["points"]] == [True, False]
    # The newest list behind the total is real, yet the total includes made-up prices.
    assert series["total"]["price_version"]["id"] == "pv-listed"
    assert series["total"]["synthetic_prices"] is True


def test_a_list_that_is_not_stored_is_unknown_not_real() -> None:
    api = make_api()
    _with_store(api, InMemoryPriceSnapshotStore())
    api.seed(cost_point(FINANCE, 1, "2", versions=(LISTED,)))
    assert _body(api)["price_versions"][0]["synthetic"] is None


def test_a_failing_price_store_leaves_the_flag_unknown_and_serves_the_cost() -> None:
    class Broken(InMemoryPriceSnapshotStore):
        def get(self, snapshot_id: str) -> PriceSnapshot | None:
            raise RuntimeError("down")

    api = make_api()
    _with_store(api, Broken())
    api.seed(cost_point(FINANCE, 1, "2", versions=(MADE_UP,)))
    body = _body(api)
    assert body["price_versions"][0]["synthetic"] is None
    assert body["series"][0]["total"]["value"] == 2.0


def test_the_no_currency_code_is_not_in_a_label() -> None:
    api = make_api()
    api.seed(cost_point(FINANCE, 1, None, currency="XXX"))
    series = _body(api)["series"][0]
    assert series["currency"] is None
    assert series["label"] == "Estimated cost (currency undetermined)"
