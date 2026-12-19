"""POST .../drafts (PRP-121 item 5): a ``lineage_push`` intent whose diff is the export."""

from __future__ import annotations

import asyncio

import pytest
from lineage_export_api_support import (  # pyright: ignore[reportMissingImports]
    ALIAS,
    CUSTOMER,
    EXPIRED,
    FINANCE,
    NOBODY,
    OPERATIONS,
    OUTSIDER,
    PREFIX,
    STEWARD,
    VIEWER,
    make_env,
)
from neurosphere_core.catalog.lineage_export import parse_export_diff

ACTIONS = "/api/v1/actions"


def _stored(env, intent_id: str):  # type: ignore[no-untyped-def]
    return asyncio.run(env.intents.get(CUSTOMER, FINANCE, intent_id))


@pytest.mark.parametrize("prefix", [PREFIX, ALIAS])
def test_a_steward_drafts_a_lineage_push_bound_to_the_export(prefix: str) -> None:
    env = make_env(connector=True)
    preview = env.preview(STEWARD).json()
    response = env.draft(STEWARD, prefix=prefix)
    assert response.status_code == 201, response.text
    intent = response.json()["intent"]
    assert intent["action_kind"] == "lineage_push"
    assert intent["target"]["entity_type"] == "unity_lineage"
    assert intent["target"]["canonical_id"].endswith(
        f":unity_catalog:lineage_export:{preview['export_id']}"
    )
    stored = _stored(env, intent["intent_id"])
    parsed = parse_export_diff(stored.intent.proposed_diff)
    assert parsed.digest == preview["digest"]
    assert {e.status.root for e in parsed.export.edges} == {"asserted"}
    assert "catalog.lineage_export_draft" in env.audit_text()
    again = env.draft(STEWARD, prefix=prefix)
    assert again.status_code == 200
    assert env.unity is not None and env.unity.writes == []


def test_body_scope_keys_are_ignored() -> None:
    env = make_env()
    response = env.draft(
        STEWARD,
        customer_id="other",
        cloud="government",
        domain_id=OPERATIONS,
        edges=[{"external_target_ref": "main.x.y"}],
    )
    assert response.status_code == 201, response.text
    stored = _stored(env, response.json()["intent"]["intent_id"])
    parsed = parse_export_diff(stored.intent.proposed_diff)
    assert parsed.export.customer_id.root == CUSTOMER
    assert parsed.export.domain_id.root == FINANCE
    assert "main.x.y" not in {e.external_target_ref.root for e in parsed.export.edges}


def test_without_a_connector_the_intent_is_advisory() -> None:
    env = make_env()
    response = env.draft(STEWARD)
    assert response.status_code == 201, response.text
    intent_id = response.json()["intent"]["intent_id"]
    validated = env.call(
        "POST", STEWARD, f"{ACTIONS}/domains/{FINANCE}/intents/{intent_id}/validate"
    )
    assert validated.status_code == 200, validated.text
    view = validated.json()
    assert view["advisory"] is True
    checks = {c["check_id"]: c for c in view["intent"]["prerequisite_results"]}
    assert "no supported write connector" in checks["write_connector_supported"]["detail"]


def test_a_purview_draft_is_advisory() -> None:
    env = make_env(connector=True)
    response = env.draft(STEWARD, target_system="purview")
    assert response.status_code == 201, response.text
    assert response.json()["intent"]["target"]["entity_type"] == "purview_lineage"


def test_an_empty_export_is_refused() -> None:
    from neurosphere_core.catalog.repo import InMemoryCatalogRepository

    env = make_env()
    env.h.app.state.catalog_repository = InMemoryCatalogRepository()
    empty = env.draft(STEWARD)
    assert empty.status_code == 422
    assert empty.json()["reason"] == "lineage_export_empty"
    assert not asyncio.run(env.intents.list(CUSTOMER, FINANCE)).items


@pytest.mark.parametrize("who", [VIEWER, NOBODY, OUTSIDER, EXPIRED])
def test_without_action_propose_in_the_domain_nothing_is_drafted(who: str) -> None:
    env = make_env()
    response = env.draft(who)
    assert response.status_code == 403, response.text
    assert not asyncio.run(env.intents.list(CUSTOMER, FINANCE)).items


def test_the_generic_intent_route_cannot_draft_a_lineage_push() -> None:
    env = make_env(connector=True)
    good = env.draft(STEWARD)
    intent = good.json()["intent"]
    body = {
        "action_kind": "lineage_push",
        "target": intent["target"],
        "target_version": intent["target_version"],
        "proposed_diff": intent["proposed_diff"],
        "idempotency_key": "idem-lineage-generic-01",
    }
    response = env.call("POST", STEWARD, f"{ACTIONS}/domains/{FINANCE}/intents", json=body)
    assert response.status_code == 403, response.text
    assert response.json()["reason"] == "governed_route_required"
