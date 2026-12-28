"""PRP-133 item 5: draft, validate, confirm, approval by a second person, apply against a fake
GitHub, verify, link and audit, through the real routes, ``ActionService`` and executor."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from ticket_api_support import (  # pyright: ignore[reportMissingImports]
    BEARER,
    CHECKER,
    CUSTOMER,
    FINANCE,
    REPOSITORY,
    STEWARD,
    TicketWorld,
    build,
    principal_id_for,
)


def _confirmed(world: TicketWorld, incident: str) -> tuple[str, str]:
    """Draft through the ticket route, validate, present and confirm: (intent id, hash)."""
    drafted = world.draft(STEWARD, incident)
    assert drafted.status_code == 201, drafted.text
    intent_id = drafted.json()["intent"]["intent"]["intent_id"]
    path = world.intent_path(intent_id)
    validated = world.post(STEWARD, f"{path}/validate")
    assert validated.status_code == 200, validated.text
    assert validated.json()["intent"]["state"] == "validated", validated.text
    presented = world.post(STEWARD, f"{path}/confirmation")
    assert presented.status_code == 200, presented.text
    bound = presented.json()["intent"]["confirmation_hash"]
    confirmed = world.post(STEWARD, f"{path}/confirm", {"confirmation_hash": bound})
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["intent"]["state"] == "awaiting_approval"
    return intent_id, bound


def _decide(world: TicketWorld, who: str, intent_id: str, bound: str) -> Any:
    body = {"decision": "approved", "reason": "incident needs a ticket", "confirmation_hash": bound}
    return world.post(who, f"{world.intent_path(intent_id)}/decisions", body)


def _execute(world: TicketWorld, intent_id: str) -> Any:
    return asyncio.run(world.executor().execute(world.key(intent_id)))


def _incident_etag(world: TicketWorld, incident: str) -> str:
    response = world.get(STEWARD, f"/api/v1/incidents/{incident}")
    assert response.status_code == 200, response.text
    return response.headers["ETag"]


def test_the_whole_governed_path() -> None:
    world = build()
    incident = world.seed()
    intent_id, bound = _confirmed(world, incident)
    assert world.github.calls == []  # nothing is sent before approval

    own = _decide(world, STEWARD, intent_id, bound)
    assert own.status_code == 403, own.text  # self-approval refused (pinned)
    approved = _decide(world, CHECKER, intent_id, bound)
    assert approved.status_code == 200, approved.text
    assert approved.json()["intent"]["state"] == "executing"

    report = _execute(world, intent_id)
    assert (report.outcome, report.state) == ("succeeded", "succeeded"), report
    issue = next(iter(world.github.issues.values()))
    stored = asyncio.run(world.actions.get(world.key(intent_id)))
    diff = {op.path: op.value for op in stored.intent.proposed_diff.operations}
    # The applied body is byte-identical to the approved one.
    assert issue["body"] == diff["/ticket/body"] and issue["title"] == diff["/ticket/title"]
    assert stored.execution is not None and stored.execution.verify_matched is True

    # The panel shows the succeeded intent, not yet linked; linking records the TicketRef.
    panel = world.get(STEWARD, world.tickets(incident)).json()
    assert [(i["intent_id"], i["state"], i["linked"]) for i in panel["intents"]] == [
        (intent_id, "succeeded", False)
    ]
    etag = _incident_etag(world, incident)
    linked = world.post(STEWARD, f"{world.tickets(incident)}/link", {"intent_id": intent_id}, etag)
    assert linked.status_code == 200, linked.text
    refs = linked.json()["ticket_refs"]
    assert len(refs) == 1
    number = issue["number"]
    assert refs[0]["system"] == "github_issues"
    assert refs[0]["ticket_key"] == f"{REPOSITORY}/issues/{number}"
    assert refs[0]["url"] == f"https://github.com/{REPOSITORY}/issues/{number}"
    linked_panel = world.get(STEWARD, world.tickets(incident)).json()
    assert [i["linked"] for i in linked_panel["intents"]] == [True]
    assert linked_panel["ticket_count"] == 1

    detail = world.get(STEWARD, f"/api/v1/incidents/{incident}").json()
    assert any(e["entry_kind"] == "ticket_created" for e in detail["timeline"])

    # Linking again is idempotent (no second reference).
    again = world.post(
        STEWARD,
        f"{world.tickets(incident)}/link",
        {"intent_id": intent_id},
        _incident_etag(world, incident),
    )
    assert again.status_code == 200 and len(again.json()["ticket_refs"]) == 1

    # Audit: ids and reason codes only; never the body, never the token.
    audit = world.audit_text()
    assert intent_id in audit and "incident.ticket_record" in audit
    assert f"{REPOSITORY}/issues/{number}" in audit
    assert diff["/ticket/body"] not in audit and "Linked evidence" not in audit
    assert BEARER not in audit

    # A new ticket for this incident now needs allow_additional.
    more = world.draft(STEWARD, incident, idempotency_key="ticket-request-0003")
    assert more.status_code == 409 and more.json()["reason"] == "ticket_exists"


def test_a_ticket_that_does_not_verify_is_closed_not_deleted() -> None:
    world = build()
    world.github.drop_after_create = True  # created, then gone: verify cannot read it back
    incident = world.seed()
    intent_id, bound = _confirmed(world, incident)
    assert _decide(world, CHECKER, intent_id, bound).status_code == 200
    report = _execute(world, intent_id)
    assert report.outcome != "succeeded"
    assert all(method != "DELETE" for method, _ in world.github.calls)
    etag = _incident_etag(world, incident)
    refused = world.post(STEWARD, f"{world.tickets(incident)}/link", {"intent_id": intent_id}, etag)
    assert refused.status_code == 409 and refused.json()["reason"] == "ticket_not_verified"


def test_link_refusals() -> None:
    world = build()
    incident = world.seed()
    drafted = world.draft(STEWARD, incident).json()["intent"]["intent"]["intent_id"]
    path = f"{world.tickets(incident)}/link"
    etag = _incident_etag(world, incident)
    not_done = world.post(STEWARD, path, {"intent_id": drafted}, etag)
    assert not_done.status_code == 409 and not_done.json()["reason"] == "ticket_not_verified"
    unknown = world.post(STEWARD, path, {"intent_id": "00000000-0000-4000-8000-00000000ffff"}, etag)
    assert unknown.status_code == 404 and unknown.json()["reason"] == "ticket_intent_not_found"
    no_match = world.post(STEWARD, path, {"intent_id": drafted})
    assert no_match.status_code in (409, 422)


@pytest.mark.parametrize("when", ["before_approval", "before_execution"])
def test_a_maker_who_lost_incident_manage_creates_no_ticket(when: str) -> None:
    """Issue #652: ``action.execute`` alone does not carry an approved ticket through."""
    world = build()
    intent_id, bound = _confirmed(world, world.seed())
    maker = principal_id_for(STEWARD)
    if when == "before_approval":
        world.rechecker.revoke(maker, CUSTOMER, FINANCE, "incident.manage")
        assert _decide(world, CHECKER, intent_id, bound).status_code == 403
    else:
        assert _decide(world, CHECKER, intent_id, bound).status_code == 200
        world.rechecker.revoke(maker, CUSTOMER, FINANCE, "incident.manage")
        report = _execute(world, intent_id)
        assert (report.outcome, report.reason) == ("failed", "permission_revoked")
    stored = asyncio.run(world.actions.get(world.key(intent_id)))
    assert (stored.state, stored.intent.status_reason) == ("failed", "permission_revoked")
    assert world.github.calls == []
