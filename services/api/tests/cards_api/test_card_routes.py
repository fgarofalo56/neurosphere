"""``/api/v1/cards`` routes (PRP-131 item 4): read, export, permissions, scope, audit."""

from __future__ import annotations

import json

import pytest

from cards_api.cards_api_support import (  # pyright: ignore[reportMissingImports]
    ADMIN,
    AGENT,
    ANALYST,
    AUDITOR,
    DEPLOYMENT,
    EXPIRED,
    FINANCE,
    GHOST_VERSION,
    NOBODY,
    OPERATIONS,
    OPS_VERSION,
    OUTSIDER,
    STEWARD,
    VERSION,
    VIEWER,
    CardsWorld,
    body,
    build,
    card_path,
    records,
)

DISCLAIMER = (
    "This card lists recorded facts. NeuroSphere does not assess, certify or guarantee safety, "
    "compliance or fitness for use."
)


@pytest.fixture
def cw() -> CardsWorld:
    return build()


def fields(response: object) -> dict[str, dict[str, object]]:
    return {f["field_id"]: f for f in response.json()["fields"]}  # type: ignore[attr-defined]


def test_an_agent_version_card_is_a_system_card_with_provenance(cw: CardsWorld) -> None:
    response = cw.get(VIEWER, card_path(FINANCE, "agent-versions", VERSION))
    assert response.status_code == 200, response.text
    card = response.json()
    assert card["card_kind"] == "agent_card" and card["subject_id"] == VERSION
    assert card["disclaimer"] == DISCLAIMER and card["template_version"] == "1"
    for field in card["fields"]:
        if field["source_kind"] == "not_recorded":
            assert field["value"] is None and field["source_ref"] is None
        else:
            assert field["value"] is not None and field["source_ref"]
    by_id = fields(response)
    assert by_id["version_label"]["source_ref"] == VERSION
    assert "state approved" in str(by_id["approval"]["value"])
    assert by_id["safety_evaluation"]["source_kind"] == "not_recorded"
    assert card["labels"]["safety_evaluation"] and card["scope_note"] is None


def test_an_agent_id_resolves_to_its_current_version(cw: CardsWorld) -> None:
    response = cw.get(VIEWER, card_path(FINANCE, "agent-versions", AGENT))
    assert response.status_code == 200, response.text
    by_id = fields(response)
    assert VERSION in str(by_id["current_version"]["value"])
    assert by_id["version_label"]["value"] == "v3"


def test_a_model_deployment_card(cw: CardsWorld) -> None:
    response = cw.get(VIEWER, card_path(FINANCE, "model-deployments", DEPLOYMENT))
    assert response.status_code == 200, response.text
    assert response.json()["card_kind"] == "model_card"
    assert fields(response)["model_name"]["value"] == "gpt-4o"


def test_the_kind_must_match_the_route(cw: CardsWorld) -> None:
    assert cw.get(VIEWER, card_path(FINANCE, "model-deployments", VERSION)).status_code == 404
    assert cw.get(VIEWER, card_path(FINANCE, "agent-versions", DEPLOYMENT)).status_code == 404


def test_the_hash_is_stable_and_moves_with_a_new_fact(cw: CardsWorld) -> None:
    path = card_path(FINANCE, "agent-versions", VERSION)
    one, two = cw.get(VIEWER, path).json(), cw.get(VIEWER, path).json()
    assert one["fields"] == two["fields"] and one["export_sha256"] == two["export_sha256"]
    cw.post(STEWARD, records(FINANCE, VERSION), body())
    three = cw.get(VIEWER, path).json()
    assert three["export_sha256"] != one["export_sha256"]
    assert len(three["safety_records"]) == 1
    assert three["safety_records"][0]["recorded_by"].startswith("commercial:contoso:entra:")


@pytest.mark.parametrize("who", [AUDITOR, OUTSIDER, NOBODY])
def test_a_reader_without_data_read_gets_403_whatever_the_id(cw: CardsWorld, who: str) -> None:
    codes = {
        cw.get(who, card_path(FINANCE, kind, subject)).status_code
        for kind in ("agent-versions", "model-deployments")
        for subject in (VERSION, DEPLOYMENT, GHOST_VERSION, OPS_VERSION, "garbage")
    }
    assert codes == {403}


def test_an_expired_user_is_refused(cw: CardsWorld) -> None:
    cw.world.h.clock.now += 3600
    assert cw.get(EXPIRED, card_path(FINANCE, "agent-versions", VERSION)).status_code == 403


def test_ghost_foreign_and_malformed_subjects_are_one_404(cw: CardsWorld) -> None:
    responses = [
        cw.get(VIEWER, card_path(FINANCE, "agent-versions", subject))
        for subject in (
            GHOST_VERSION,
            OPS_VERSION,
            "garbage",
            "commercial:contoso:x:agent_version:a",
        )
    ]
    assert {r.status_code for r in responses} == {404}
    shapes = {
        tuple(
            sorted((k, v) for k, v in r.json().items() if k not in ("instance", "correlation_id"))
        )
        for r in responses
    }
    assert len(shapes) == 1
    # The other domain's version is reachable only through its own domain.
    assert cw.get(OUTSIDER, card_path(OPERATIONS, "agent-versions", OPS_VERSION)).status_code == 200


def test_viewers_cannot_export_and_nothing_is_audited_for_the_refusal(cw: CardsWorld) -> None:
    before = len(cw.world.records())
    for who in (VIEWER, AUDITOR, ADMIN, OUTSIDER, NOBODY):
        for subject in (VERSION, GHOST_VERSION):
            response = cw.get(who, card_path(FINANCE, "agent-versions", subject, export=True))
            assert response.status_code == 403, (who, subject)
    assert len(cw.world.records()) == before


def test_an_analyst_exports_json_and_one_audit_record_carries_ids_and_the_hash(
    cw: CardsWorld,
) -> None:
    path = card_path(FINANCE, "agent-versions", VERSION, export=True)
    card = cw.get(VIEWER, card_path(FINANCE, "agent-versions", VERSION)).json()
    before = len(cw.world.records())
    response = cw.get(ANALYST, path, format="json")
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("application/json")
    assert response.headers["content-disposition"].startswith("attachment")
    exported = response.json()
    assert (
        exported["export_sha256"] == card["export_sha256"] and exported["disclaimer"] == DISCLAIMER
    )
    new = cw.world.records()[before:]
    assert len(new) == 1
    record = json.dumps(new[0].model_dump(mode="json"))
    assert "card.export" in record and VERSION in record
    assert "state_digest" in record
    # No card content (values, labels, free text) reaches the audit record.
    for needle in ("support-bot", "state approved", DISCLAIMER):
        assert needle not in record.replace(VERSION, "")


def test_markdown_export_carries_the_line_and_the_hash(cw: CardsWorld) -> None:
    cw.post(STEWARD, records(FINANCE, VERSION), body())
    response = cw.get(
        ANALYST, card_path(FINANCE, "agent-versions", VERSION, export=True), format="markdown"
    )
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/markdown")
    text = response.text
    assert DISCLAIMER in text and "Export SHA-256: " in text
    assert "| Latest safety evaluation record |" in text and "not reported" in text
    card = cw.get(VIEWER, card_path(FINANCE, "agent-versions", VERSION)).json()
    assert card["export_sha256"] in text


def test_an_export_of_a_ghost_or_foreign_subject_is_one_404_for_an_analyst(cw: CardsWorld) -> None:
    codes = {
        cw.get(ANALYST, card_path(FINANCE, "agent-versions", s, export=True)).status_code
        for s in (GHOST_VERSION, OPS_VERSION, "garbage")
    }
    assert codes == {404}
    assert (
        cw.get(ANALYST, card_path(FINANCE, "model-deployments", VERSION, export=True)).status_code
        == 404
    )
    assert (
        cw.get(
            ANALYST, card_path(FINANCE, "agent-versions", VERSION, export=True), format="pdf"
        ).status_code
        == 422
    )


def test_an_export_fails_closed_when_the_audit_store_is_gone(cw: CardsWorld) -> None:
    cw.world.h.app.state.audit_repository = None
    response = cw.get(ANALYST, card_path(FINANCE, "agent-versions", VERSION, export=True))
    assert response.status_code == 503 and response.json()["reason"] == "audit_unavailable"


def test_the_card_routes_answer_503_with_a_reason_when_the_component_is_off(cw: CardsWorld) -> None:
    from neurosphere_api.cards import configure_cards

    configure_cards(cw.world.h.app, None, "setting_off")
    response = cw.get(VIEWER, card_path(FINANCE, "agent-versions", VERSION))
    assert response.status_code == 503 and response.json()["reason"] == "setting_off"
    assert cw.get(NOBODY, card_path(FINANCE, "agent-versions", VERSION)).status_code == 403
