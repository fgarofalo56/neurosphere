"""PRP-132 item 4: incident routes, lifecycle, scope and audit (AC4, AC5)."""

from __future__ import annotations

from typing import Any

import pytest
from authz.authz_helpers import FINANCE, OPERATIONS  # pyright: ignore[reportMissingImports]

from .incidents_api_support import ADMIN as ADMIN_USER
from .incidents_api_support import AUDITOR as AUDITOR_USER
from .incidents_api_support import (
    BASE,
    EXPIRED,
    OUTSIDER,
    STEWARD,
    VIEWER,
    IncidentWorld,
    build,
    person,
)
from .incidents_api_support import NOBODY as NOBODY_USER

SECRET_NOTE = "token=" + "q7Zx" * 10


@pytest.fixture
def world() -> IncidentWorld:
    return build()


def _problem(response: Any) -> dict[str, Any]:
    return response.json()


def test_a_reader_lists_only_their_domains_incidents(world: IncidentWorld) -> None:
    fin = world.seed(FINANCE)
    ops = world.seed(OPERATIONS, subject="commercial:contoso:foundry:agent:ops-bot")
    listed = world.get(VIEWER, BASE)
    assert listed.status_code == 200, listed.text
    ids = [i["incident_id"] for i in listed.json()["items"]]
    assert ids == [fin] and ops not in ids
    # Filters narrow; a domain outside the scope is 403 and recorded.
    assert world.get(VIEWER, BASE, status="resolved").json()["items"] == []
    assert world.get(VIEWER, BASE, source="policy_violation").json()["items"]
    denied = world.get(VIEWER, BASE, domain=OPERATIONS)
    assert denied.status_code == 403
    assert any(a.reason == "target_out_of_scope" for a in world.denials.attempts)


def test_entity_filter_is_the_map_lookup(world: IncidentWorld) -> None:
    fin = world.seed(FINANCE)
    found = world.get(VIEWER, BASE, entity_id="commercial:contoso:foundry:agent:claims-bot")
    assert [i["incident_id"] for i in found.json()["items"]] == [fin]
    none = world.get(VIEWER, BASE, entity_id="commercial:contoso:foundry:agent:other")
    assert none.json()["items"] == []


def test_a_foreign_incident_is_404_with_a_recorded_denial(world: IncidentWorld) -> None:
    ops = world.seed(OPERATIONS, subject="commercial:contoso:foundry:agent:ops-bot")
    for path in (f"{BASE}/{ops}", f"{BASE}/inc-missing-1"):
        response = world.get(VIEWER, path)
        assert response.status_code == 404
        assert _problem(response)["reason"] == "incident_not_found"
    assert sum(a.reason == "incident_not_found" for a in world.denials.attempts) == 2
    # The outsider (steward of OPERATIONS) cannot act on a FINANCE incident either.
    fin = world.seed(FINANCE)
    assert world.post(OUTSIDER, f"{BASE}/{fin}/acknowledge", etag='"x"').status_code == 404


def test_detail_has_timeline_and_etag(world: IncidentWorld) -> None:
    fin = world.seed(FINANCE)
    detail = world.get(VIEWER, f"{BASE}/{fin}")
    assert detail.status_code == 200
    body = detail.json()
    assert body["status"] == "open"
    assert [e["entry_kind"] for e in body["timeline"]] == ["opened"]
    assert body["links"] == [{"link_kind": "policy_violation", "ref": "violation-1"}]
    assert detail.headers["ETag"] == body["etag"]


def test_lifecycle_acknowledge_resolve_reopen_is_audited(world: IncidentWorld) -> None:
    fin = world.seed(FINANCE)
    missing = world.post(STEWARD, f"{BASE}/{fin}/acknowledge")
    assert missing.status_code == 422 and _problem(missing)["reason"] == "precondition_required"
    stale = world.post(STEWARD, f"{BASE}/{fin}/acknowledge", etag='"nope"')
    assert stale.status_code == 409
    acked = world.post(STEWARD, f"{BASE}/{fin}/acknowledge", etag=world.etag(STEWARD, fin))
    assert acked.status_code == 200, acked.text
    assert acked.json()["status"] == "acknowledged" and acked.json()["acknowledged_at"]
    again = world.post(STEWARD, f"{BASE}/{fin}/acknowledge", etag=acked.headers["ETag"])
    assert again.status_code == 409
    assert _problem(again)["reason"] == "incident_illegal_transition"
    resolved = world.post(STEWARD, f"{BASE}/{fin}/resolve", etag=acked.headers["ETag"])
    assert resolved.json()["status"] == "resolved" and resolved.json()["resolved_at"]
    # A resolved incident refuses edits except reopen.
    for path, body in (
        (f"{BASE}/{fin}/comment", {"text": "late"}),
        (f"{BASE}/{fin}/acknowledge", None),
    ):
        refused = world.post(STEWARD, path, body, etag=resolved.headers["ETag"])
        assert refused.status_code == 409
        assert _problem(refused)["reason"] == "incident_resolved"
    reopened = world.post(STEWARD, f"{BASE}/{fin}/reopen", etag=resolved.headers["ETag"])
    assert reopened.json()["status"] == "open"
    operations = [r.operation for r in world.records() if r.outcome != "denied"]
    for op in ("incident.acknowledge", "incident.resolve", "incident.reopen"):
        assert op in operations
    kinds = [e["entry_kind"] for e in world.get(STEWARD, f"{BASE}/{fin}").json()["timeline"]]
    assert kinds.count("status_changed") == 3
    classes = [e.event_class for e in world.published.events]
    assert classes == ["incident_status_changed"] * 3
    assert all(e.domain_id == FINANCE for e in world.published.events)


def test_reopening_a_superseded_incident_is_409(world: IncidentWorld) -> None:
    fin = world.seed(FINANCE)
    resolved = world.post(STEWARD, f"{BASE}/{fin}/resolve", etag=world.etag(STEWARD, fin))
    assert resolved.status_code == 200, resolved.text
    world.h.clock.now += 20 * 60  # past the 15-minute cooldown
    newer = world.seed(FINANCE, occurrence="2")
    assert newer != fin
    refused = world.post(STEWARD, f"{BASE}/{fin}/reopen", etag=resolved.headers["ETag"])
    assert refused.status_code == 409
    assert _problem(refused)["reason"] == "incident_superseded"
    assert world.get(STEWARD, f"{BASE}/{fin}").json()["status"] == "resolved"
    failed = [r for r in world.records() if r.operation == "incident.reopen"]
    assert failed == []  # refused before the audited change began


@pytest.mark.parametrize("who", [VIEWER, ADMIN_USER])
def test_readers_and_admin_cannot_manage(world: IncidentWorld, who: str) -> None:
    fin = world.seed(FINANCE)
    etag = world.etag(VIEWER, fin)
    for action in ("acknowledge", "resolve", "reopen"):
        assert world.post(who, f"{BASE}/{fin}/{action}", etag=etag).status_code == 403
    assert world.post(who, f"{BASE}/{fin}/comment", {"text": "x"}, etag=etag).status_code == 403


def test_auditor_and_nobody_cannot_read(world: IncidentWorld) -> None:
    fin = world.seed(FINANCE)
    assert world.get(AUDITOR_USER, BASE).status_code == 403
    assert world.get(NOBODY_USER, f"{BASE}/{fin}").status_code == 403


def test_an_expired_steward_is_refused_at_execution(world: IncidentWorld) -> None:
    fin = world.seed(FINANCE)
    etag = world.etag(STEWARD, fin)
    world.h.clock.advance(5)
    assert world.post(EXPIRED, f"{BASE}/{fin}/acknowledge", etag=etag).status_code == 403


def test_assign_needs_a_person_with_data_read_in_the_domain(world: IncidentWorld) -> None:
    fin = world.seed(FINANCE)
    viewer = person(VIEWER)
    etag = world.etag(STEWARD, fin)
    refused = world.post(STEWARD, f"{BASE}/{fin}/assign", {"owner_id": viewer}, etag=etag)
    assert refused.status_code == 422
    assert _problem(refused)["reason"] == "incident_assignee_not_allowed"
    world.assignees.grant(viewer, "contoso", OPERATIONS, "data.read")
    assert (
        world.post(STEWARD, f"{BASE}/{fin}/assign", {"owner_id": viewer}, etag=etag).status_code
        == 422
    )
    world.assignees.grant(viewer, "contoso", FINANCE, "data.read")
    assigned = world.post(STEWARD, f"{BASE}/{fin}/assign", {"owner_id": viewer}, etag=etag)
    assert assigned.status_code == 200, assigned.text
    assert assigned.json()["owner_id"] == viewer
    for bad in ("commercial:fabrikam:entra:person:p-" + "a" * 64, "someone@example.com"):
        r = world.post(
            STEWARD, f"{BASE}/{fin}/assign", {"owner_id": bad}, etag=assigned.headers["ETag"]
        )
        assert r.status_code == 422


def test_comments_are_plain_bounded_text_and_never_audited(world: IncidentWorld) -> None:
    fin = world.seed(FINANCE)
    etag = world.etag(STEWARD, fin)
    too_long = world.post(STEWARD, f"{BASE}/{fin}/comment", {"text": "x" * 2001}, etag=etag)
    assert too_long.status_code == 422
    ok = world.post(STEWARD, f"{BASE}/{fin}/comment", {"text": SECRET_NOTE}, etag=etag)
    assert ok.status_code == 200, ok.text
    notes = [e["note"] for e in world.get(STEWARD, f"{BASE}/{fin}").json()["timeline"]]
    assert SECRET_NOTE in notes
    dumped = " ".join(r.model_dump_json() for r in world.records())
    assert SECRET_NOTE not in dumped
    assert "incident.comment" in dumped


def test_unconfigured_list_answers_available_false(world: IncidentWorld) -> None:
    from neurosphere_api.incidents import configure_incidents

    configure_incidents(world.h.app, None, "setting_off")
    response = world.get(VIEWER, BASE)
    assert response.status_code == 200
    assert response.json() == {
        "available": False,
        "unavailable_reason": "setting_off",
        "items": [],
        "truncated": False,
    }
    assert world.get(VIEWER, f"{BASE}/inc-x-1").status_code == 503
