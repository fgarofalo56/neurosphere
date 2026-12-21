"""``/api/v1/evaluation/safety`` routes (PRP-131 item 2): record, replay, unknown, no content."""

from __future__ import annotations

import pytest
from authz.authz_helpers import principal_id_for  # pyright: ignore[reportMissingImports]

from cards_api.cards_api_support import (  # pyright: ignore[reportMissingImports]
    ADMIN,
    AGENT,
    ANALYST,
    AUDITOR,
    DEPLOYMENT,
    EVALUATION_ID,
    EXPIRED,
    FINANCE,
    GHOST_VERSION,
    NOBODY,
    OPERATIONS,
    OPS_VERSION,
    OUTSIDER,
    STEWARD,
    STEWARD_2,
    VERSION,
    VIEWER,
    CardsWorld,
    body,
    build,
    key,
    records,
)


@pytest.fixture
def cw() -> CardsWorld:
    return build()


def test_a_steward_records_with_server_set_identity(cw: CardsWorld) -> None:
    response = cw.post(STEWARD, records(FINANCE, VERSION), body())
    assert response.status_code == 201, response.text
    record = response.json()
    assert record["recorded_by"] == principal_id_for(STEWARD)
    assert record["recorded_at"].endswith("Z") and record["origin"] == "imported"
    assert record["subject_id"] == VERSION and record["domain_id"] == FINANCE
    assert record["customer_id"] == "contoso"
    # Unknown stays unknown: counts not given are null, never 0; no pass flag was reported.
    assert record["findings_by_severity"] == {
        "critical": 0,
        "high": 2,
        "medium": None,
        "low": None,
        "info": None,
    }
    assert record["passed"] is None
    listed = cw.get(VIEWER, records(FINANCE, VERSION))
    assert listed.status_code == 200
    assert listed.json()["items"][0]["record_id"] == record["record_id"]
    assert listed.json()["available"] is True
    kinds = cw.kinds()
    assert "before" in kinds and "after" in kinds


def test_the_record_appears_on_the_subjects_card(cw: CardsWorld) -> None:
    created = cw.post(STEWARD, records(FINANCE, VERSION), body()).json()
    card = cw.get(VIEWER, f"/api/v1/cards/domains/{FINANCE}/agent-versions/{VERSION}")
    assert card.status_code == 200, card.text
    fields = {f["field_id"]: f for f in card.json()["fields"]}
    assert fields["safety_evaluation"]["source_ref"] == created["record_id"]
    assert fields["safety_evaluation"]["source_kind"] == "safety_evaluation"


def test_a_second_post_with_the_same_key_is_a_no_op(cw: CardsWorld) -> None:
    payload = body()
    first = cw.post(STEWARD, records(FINANCE, VERSION), payload)
    audit_count = len(cw.world.records())
    again = cw.post(STEWARD, records(FINANCE, VERSION), payload)
    assert first.status_code == 201 and again.status_code == 200
    assert again.json() == first.json()
    assert len(cw.world.records()) == audit_count


def test_the_same_key_with_another_body_is_409(cw: CardsWorld) -> None:
    payload = body()
    cw.post(STEWARD, records(FINANCE, VERSION), payload)
    changed = cw.post(STEWARD, records(FINANCE, VERSION), {**payload, "passed": True})
    assert changed.status_code == 409
    assert changed.json()["reason"] == "safety_record_conflict"
    only = cw.get(VIEWER, records(FINANCE, VERSION)).json()["items"]
    assert len(only) == 1 and only[0]["passed"] is None


def test_two_stewards_with_one_key_do_not_collide(cw: CardsWorld) -> None:
    shared = key()
    one = cw.post(STEWARD, records(FINANCE, VERSION), body(idempotency_key=shared))
    two = cw.post(STEWARD_2, records(FINANCE, VERSION), body(idempotency_key=shared, passed=False))
    assert one.status_code == two.status_code == 201
    assert one.json()["record_id"] != two.json()["record_id"]
    assert len(cw.get(VIEWER, records(FINANCE, VERSION)).json()["items"]) == 2


@pytest.mark.parametrize("extra", ["prompt", "output", "text", "notes", "summary", "findings_text"])
def test_the_request_has_no_place_for_text(cw: CardsWorld, extra: str) -> None:
    response = cw.post(STEWARD, records(FINANCE, VERSION), {**body(), extra: "canary-attack-text"})
    assert response.status_code == 422
    assert "canary-attack-text" not in response.text
    assert cw.get(VIEWER, records(FINANCE, VERSION)).json()["items"] == []


def test_a_count_cannot_be_negative_or_boolean_and_unknown_is_not_zero(cw: CardsWorld) -> None:
    for bad in ({"critical": -1}, {"high": True}, {"low": 1.5}, {"info": "3"}):
        response = cw.post(STEWARD, records(FINANCE, VERSION), body(findings=bad))
        assert response.status_code == 422, bad
    omitted = cw.post(STEWARD, records(FINANCE, VERSION), body(findings=None))
    assert omitted.status_code == 201
    assert set(omitted.json()["findings_by_severity"].values()) == {None}


def test_recorded_by_and_customer_cannot_be_set_by_the_caller(cw: CardsWorld) -> None:
    for forged in ("recorded_by", "recorded_at", "customer_id", "record_id", "origin"):
        response = cw.post(STEWARD, records(FINANCE, VERSION), {**body(), forged: "x"})
        assert response.status_code == 422, forged


@pytest.mark.parametrize("who", [VIEWER, ANALYST, AUDITOR, ADMIN, OUTSIDER, NOBODY])
def test_other_callers_are_refused_before_anything_is_looked_up(cw: CardsWorld, who: str) -> None:
    # The same 403 for a real subject, a ghost and another domain's subject: no oracle.
    answers = {
        cw.post(who, records(FINANCE, subject), body()).status_code
        for subject in (VERSION, GHOST_VERSION, OPS_VERSION, AGENT)
    }
    assert answers == {403}
    assert cw.get(VIEWER, records(FINANCE, VERSION)).json()["items"] == []


def test_an_expired_steward_is_refused(cw: CardsWorld) -> None:
    cw.world.h.clock.now += 3600
    assert cw.post(EXPIRED, records(FINANCE, VERSION), body()).status_code == 403


def test_a_steward_of_another_domain_cannot_write_into_this_one(cw: CardsWorld) -> None:
    denied = cw.post(OUTSIDER, records(FINANCE, VERSION), body())
    assert denied.status_code == 403
    # Even the right path of their own domain finds no such subject here.
    assert cw.post(OUTSIDER, records(OPERATIONS, VERSION), body()).status_code == 404


def test_a_ghost_foreign_and_wrong_domain_subject_are_one_404(cw: CardsWorld) -> None:
    responses = [
        cw.post(STEWARD, records(FINANCE, GHOST_VERSION), body()),
        cw.post(STEWARD, records(FINANCE, OPS_VERSION), body()),
        cw.post(STEWARD, records(FINANCE, "not-a-canonical-id"), body()),
    ]
    assert {r.status_code for r in responses} == {404}
    shapes = {
        tuple(
            sorted((k, v) for k, v in r.json().items() if k not in ("instance", "correlation_id"))
        )
        for r in responses
    }
    assert len(shapes) == 1
    assert cw.get(VIEWER, records(FINANCE, GHOST_VERSION)).status_code == 404
    assert cw.get(VIEWER, records(FINANCE, OPS_VERSION)).status_code == 404


def test_an_agent_or_unknown_kind_cannot_be_recorded_against(cw: CardsWorld) -> None:
    response = cw.post(STEWARD, records(FINANCE, AGENT), body())
    assert response.status_code == 422
    assert response.json()["reason"] == "safety_subject_kind_unsupported"
    assert cw.post(STEWARD, records(FINANCE, DEPLOYMENT), body()).status_code == 201


def test_from_evaluation_copies_pointers_not_scores(cw: CardsWorld) -> None:
    cw.put_evaluation()
    path = f"{records(FINANCE, VERSION)}/from-evaluation/{EVALUATION_ID}"
    made = cw.post(STEWARD, path)
    assert made.status_code == 201, made.text
    record = made.json()
    assert record["origin"] == "internal" and record["method"] == "content_safety_eval"
    assert record["dataset"] == {"dataset_id": "ds:support-golden", "dataset_version": "2026.09.1"}
    assert f"evaluation:{EVALUATION_ID}" in record["evidence_refs"]
    assert set(record["findings_by_severity"].values()) == {None} and record["passed"] is None
    assert "0.82" not in made.text
    again = cw.post(STEWARD, path)
    assert again.status_code == 200 and again.json() == record
    other = cw.post(STEWARD_2, path)
    assert other.status_code == 201 and other.json()["record_id"] != record["record_id"]


def test_from_evaluation_is_one_404_for_missing_foreign_and_other_subject(cw: CardsWorld) -> None:
    cw.put_evaluation()
    cw.put_evaluation(evaluation_id="eval:other-subject", subject_id=DEPLOYMENT)
    cw.put_evaluation(evaluation_id="eval:ops", domain_id=OPERATIONS)
    responses = [
        cw.post(STEWARD, f"{records(FINANCE, VERSION)}/from-evaluation/{e}")
        for e in ("eval:ghost", "eval:other-subject", "eval:ops")
    ]
    assert {r.status_code for r in responses} == {404}
    # A caller without the permission gets 403 for the evaluation that exists and the one that
    # does not: nothing about it can be learned.
    for who in (VIEWER, OUTSIDER):
        codes = {
            cw.post(who, f"{records(FINANCE, VERSION)}/from-evaluation/{e}").status_code
            for e in (EVALUATION_ID, "eval:ghost")
        }
        assert codes == {403}


def test_a_listing_never_includes_another_domains_records(cw: CardsWorld) -> None:
    cw.post(STEWARD, records(FINANCE, VERSION), body())
    other = cw.get(OUTSIDER, records(OPERATIONS, VERSION))
    assert other.status_code == 404
    assert cw.get(OUTSIDER, records(FINANCE, VERSION)).status_code == 403


def test_audit_payloads_hold_ids_and_hashes_only(cw: CardsWorld) -> None:
    canary = "canary-evidence-9f8e7d"
    cw.post(
        STEWARD,
        records(FINANCE, VERSION),
        body(
            tool_ref="canary-tool-1a2b3c",
            attack_categories=["canary-category-4d5e6f"],
            evidence_refs=[canary],
        ),
    )
    text = cw.audit_text()
    for needle in (canary, "canary-tool-1a2b3c", "canary-category-4d5e6f", "reports.example"):
        assert needle not in text


def test_the_list_reports_unavailable_when_the_component_is_off(cw: CardsWorld) -> None:
    from neurosphere_api.evaluation.safety import configure_safety_records

    configure_safety_records(cw.world.h.app, None, "setting_off")
    listed = cw.get(VIEWER, records(FINANCE, VERSION))
    assert listed.status_code == 200
    assert listed.json() == {
        "available": False,
        "unavailable_reason": "setting_off",
        "items": [],
        "truncated": False,
    }
    assert cw.post(STEWARD, records(FINANCE, VERSION), body()).status_code == 503
    assert cw.get(NOBODY, records(FINANCE, VERSION)).status_code == 403
