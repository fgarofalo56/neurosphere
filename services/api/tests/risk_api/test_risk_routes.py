"""``/api/v1/risk`` routes (PRP-127 item 4; criteria 1, 2 and 6)."""

from __future__ import annotations

import pytest
from authz.authz_helpers import FINANCE, principal_id_for  # pyright: ignore[reportMissingImports]
from fastapi.routing import iter_route_contexts
from neurosphere_api.risk import configure_risk_register

from risk_api.risk_api_support import (  # pyright: ignore[reportMissingImports]
    ADMIN,
    BASE,
    FIN_AGENT,
    FIN_AGENT_2,
    OPS_AGENT,
    STEWARD,
    VIEWER,
    RiskWorld,
    answers,
    build,
    systems,
)


@pytest.fixture
def rw() -> RiskWorld:
    return build()


def test_create_register_and_retire_a_system(rw: RiskWorld) -> None:
    created = rw.create(member_ids=[FIN_AGENT, FIN_AGENT_2])
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["state"] == "draft" and body["version"] == 1
    assert created.headers["ETag"] == body["etag"]
    path = f"{systems()}/claims"
    registered = rw.post(STEWARD, f"{path}/register", etag=body["etag"])
    assert registered.status_code == 200, registered.text
    assert registered.json()["state"] == "registered"
    retired = rw.post(STEWARD, f"{path}/retire", etag=registered.headers["ETag"])
    assert retired.status_code == 200 and retired.json()["state"] == "retired"


def test_a_member_not_visible_is_one_422_body(rw: RiskWorld) -> None:
    hidden = rw.create(member_ids=[FIN_AGENT, OPS_AGENT])  # visible to nobody here? other domain
    missing = rw.create(member_ids=[FIN_AGENT, "commercial:contoso:foundry:agent:ghost"])
    assert hidden.status_code == missing.status_code == 422
    strip = lambda r: {k: v for k, v in r.json().items() if k not in ("instance", "correlation_id")}  # noqa: E731
    assert strip(hidden) == strip(missing)
    assert hidden.json()["reason"] == "member_not_visible"


def test_a_change_needs_if_match(rw: RiskWorld) -> None:
    rw.create()
    path = f"{systems()}/claims"
    response = rw.post(STEWARD, f"{path}/register")
    assert response.status_code == 422
    assert response.json()["reason"] == "precondition_required"
    stale = rw.post(STEWARD, f"{path}/register", etag='"stale"')
    assert stale.status_code == 409


def test_update_replaces_the_statements(rw: RiskWorld) -> None:
    etag = rw.create().json()["etag"]
    body = {"display_name": "Renamed", "member_ids": [FIN_AGENT_2], "intended_use": "x"}
    response = rw.put(STEWARD, f"{systems()}/claims", body, etag=etag)
    assert response.status_code == 200, response.text
    assert response.json()["member_ids"] == [FIN_AGENT_2]
    assert response.json()["version"] == 2


def test_record_a_determination_and_read_who_and_when(rw: RiskWorld) -> None:
    etag = rw.create().json()["etag"]
    path = f"{systems()}/claims/determinations"
    made = rw.post(ADMIN, path, {"tier": "limited", "answers": answers()}, etag=etag)
    assert made.status_code == 201, made.text
    record = made.json()
    assert record["determined_by"] == principal_id_for(ADMIN)
    assert record["tier"] == "limited"
    detail = rw.get(VIEWER, f"{systems()}/claims")
    assert detail.status_code == 200
    current = detail.json()["current_determination"]
    assert current["determination_id"] == record["determination_id"]
    assert current["determined_by"] and current["determined_at"]
    listed = rw.get(VIEWER, path)
    assert [d["tier"] for d in listed.json()["items"]] == ["limited"]


def test_determined_by_in_the_body_is_refused(rw: RiskWorld) -> None:
    etag = rw.create().json()["etag"]
    body = {"tier": "high", "answers": answers(), "determined_by": principal_id_for(VIEWER)}
    response = rw.post(STEWARD, f"{systems()}/claims/determinations", body, etag=etag)
    assert response.status_code == 422


def test_incomplete_answers_are_refused(rw: RiskWorld) -> None:
    etag = rw.create().json()["etag"]
    body = {"tier": "high", "answers": answers(drop=("sensitive-data",))}
    response = rw.post(STEWARD, f"{systems()}/claims/determinations", body, etag=etag)
    assert response.status_code == 422
    assert response.json()["reason"] == "answers_incomplete"


def test_the_questionnaire_is_readable(rw: RiskWorld) -> None:
    response = rw.get(VIEWER, f"{BASE}/questionnaires/ai-use-v1")
    assert response.status_code == 200
    body = response.json()
    assert body["framework"] == "internal" and len(body["questions"]) >= 8
    assert "not_determined" in body["tiers"]
    assert rw.get(VIEWER, f"{BASE}/questionnaires/nope").status_code == 404


def test_the_list_says_unavailable_instead_of_failing(rw: RiskWorld) -> None:
    configure_risk_register(rw.world.h.app, None, "setting_off")
    response = rw.get(VIEWER, systems())
    assert response.status_code == 200
    assert response.json() == {
        "available": False,
        "unavailable_reason": "setting_off",
        "items": [],
        "truncated": False,
    }
    assert rw.create().status_code == 503


def test_allowed_reads_are_audited_by_count_only(rw: RiskWorld) -> None:
    rw.create()
    response = rw.get(VIEWER, systems())
    assert response.status_code == 200 and len(response.json()["items"]) == 1
    reads = [r for r in rw.records() if r.operation == "risk.system_list"]
    assert reads, "an allowed read appends one record"
    assert "Customer-authored intended use" not in str([r.model_dump() for r in rw.records()])


def test_routes_are_under_the_documented_prefix(rw: RiskWorld) -> None:
    paths = {getattr(c, "path", "") for c in iter_route_contexts(rw.world.h.app.routes)}
    expected = {
        f"{BASE}/questionnaires/{{template_id}}",
        f"{BASE}/domains/{{domain}}/systems",
        f"{BASE}/domains/{{domain}}/systems/{{system_id}}",
        f"{BASE}/domains/{{domain}}/systems/{{system_id}}/register",
        f"{BASE}/domains/{{domain}}/systems/{{system_id}}/retire",
        f"{BASE}/domains/{{domain}}/systems/{{system_id}}/determinations",
        f"{BASE}/domains/{{domain}}/systems/{{system_id}}/assessments",
        f"{BASE}/domains/{{domain}}/systems/{{system_id}}/assessments/{{assessment_id}}"
        "/versions/{version}",
        f"{BASE}/domains/{{domain}}/systems/{{system_id}}/assessments/{{assessment_id}}"
        "/versions/{version}/submit",
    }
    assert expected <= paths
    assert FINANCE  # the harness domain
