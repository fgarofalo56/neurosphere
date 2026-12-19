"""``POST /api/v1/catalog/access/could`` (PRP-119 item 4, criteria 1, 2, 3 and 7)."""

from __future__ import annotations

import json

import pytest
from authz.authz_helpers import FINANCE  # pyright: ignore[reportMissingImports]
from catalog_could_support import (  # pyright: ignore[reportMissingImports]
    COULD,
    COULD_ALIAS,
    asset_id,
    build_world,
    identity_id,
)
from ui_adapters_api.adapter_support import (  # pyright: ignore[reportMissingImports]
    STEWARD_BOTH,
    VIEWER,
    World,
    agent_id,
)

PII_WRITE = {"sensitivity_categories": ["pii"], "min_access": "write"}


@pytest.fixture
def world() -> World:
    return build_world()


def test_viewer_gets_only_in_scope_rows_with_identity_entitlement_and_asset(world: World) -> None:
    response = world.post(VIEWER, COULD, PII_WRITE)
    assert response.status_code == 200, response.text
    body = response.json()
    assert [r["access"] for r in body["rows"]] == ["admin"]
    row = body["rows"][0]
    assert row["subject_id"] == agent_id("fin-a1")
    assert row["identity_id"] == identity_id("wi-fin")
    assert row["asset_id"] == asset_id("customers")
    assert row["grant_kind"] == "app_role_assignment"
    assert row["plane"] == "data"
    assert row["sensitivity_source"] == "curated"
    assert row["did"] is True  # an observed read inside the window
    text = json.dumps(body)
    for fragment in ("ops-b1", "wi-ops", "ledger", "Asset ledger", "operations"):
        assert fragment not in text, fragment


def test_coverage_is_always_present_and_never_complete(world: World) -> None:
    body = world.post(VIEWER, COULD, PII_WRITE).json()
    cov = body["coverage"]
    assert cov["state"] == "partial"
    assert cov["identities_by_state"]["collected"] == 1  # the operations identity is not counted
    assert cov["planes_collected"] == ["azure_rbac"]
    assert "mostly not collected" in cov["data_plane_statement"]
    assert body["label_coverage"] is not None
    assert body["truncated"] is False


def test_nothing_collected_returns_coverage_and_no_rows() -> None:
    world = build_world(collected=False)
    body = world.post(VIEWER, COULD, PII_WRITE).json()
    assert body["rows"] == []
    assert body["coverage"]["state"] == "not_collected"
    assert body["coverage"]["identities_by_state"]["not_collected"] == 1


def test_alias_serves_the_same_answer(world: World) -> None:
    canonical = world.post(VIEWER, COULD, PII_WRITE).json()
    alias = world.post(VIEWER, COULD_ALIAS, PII_WRITE)
    assert alias.status_code == 200
    assert alias.json()["rows"] == canonical["rows"]


def test_body_supplied_scope_fields_are_refused(world: World) -> None:
    for extra in ({"customer_id": "fabrikam"}, {"cloud": "government"}, {"scope": "x"}):
        response = world.post(VIEWER, COULD, {**PII_WRITE, **extra})
        assert response.status_code == 422, response.text


def test_requested_other_domain_reads_as_nothing(world: World) -> None:
    body = world.post(
        VIEWER, COULD, {"domain_ids": ["commercial:contoso:catalog:domain:operations"]}
    )
    assert body.status_code == 200
    assert body.json()["rows"] == []
    assert body.json()["assets"] == []


def test_both_domains_for_a_steward_of_both(world: World) -> None:
    body = world.post(STEWARD_BOTH, COULD, PII_WRITE).json()
    assert {r["asset_id"] for r in body["rows"]} == {asset_id("customers"), asset_id("ledger")}
    assert body["coverage"]["identities_by_state"]["collected"] == 2


def test_budget_lowers_ceilings_and_truncates(world: World) -> None:
    body = world.post(
        STEWARD_BOTH, COULD, {"sensitivity_categories": ["pii"], "budget": {"max_rows": 1}}
    ).json()
    assert len(body["rows"]) == 1
    assert body["truncated"] is True
    assert body["truncated_reason"] == "max_rows"
    assert body["bound"]["max_rows"] == 1


def test_too_many_asset_ids_answers_422_with_reason(world: World) -> None:
    ids = [asset_id(f"a{i}") for i in range(51)]
    response = world.post(VIEWER, COULD, {"asset_ids": ids})
    assert response.status_code == 422
    assert response.json()["reason"] == "too_many_assets"


def test_unknown_sensitivity_category_is_refused(world: World) -> None:
    assert world.post(VIEWER, COULD, {"sensitivity_categories": ["bogus"]}).status_code == 422


def test_viewer_domain_constant_is_finance() -> None:
    assert FINANCE.endswith(":finance")
