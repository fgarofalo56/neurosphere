"""PRP-133 item 4: the ticket panel, the governed draft route and its refusals."""

from __future__ import annotations

from ticket_api_support import (  # pyright: ignore[reportMissingImports]
    ACTIONS,
    FIN_AGENT,
    KEY,
    OPS_AGENT,
    REPOSITORY,
    STEWARD,
    build,
)


def test_panel_lists_systems_and_the_exact_ticket() -> None:
    world = build()
    incident = world.seed()
    response = world.get(STEWARD, world.tickets(incident), idempotency_key=KEY)
    assert response.status_code == 200, response.text
    body = response.json()
    systems = {s["system"]: s for s in body["systems"]}
    assert systems["github_issues"]["available"] is True
    for name in ("servicenow", "jira"):
        assert systems[name]["status"] == "not_built" and not systems[name]["available"]
        assert systems[name]["verification_file"] in systems[name]["reason"]
    preview = body["preview"]
    assert preview["repository"] == REPOSITORY and preview["labels"] == []
    assert f"NeuroSphere incident {incident}" in preview["body"]
    assert FIN_AGENT in preview["body"]
    assert "never deleted" in preview["undo"]
    assert body["intents"] == [] and body["ticket_count"] == 0
    # The preview with the request key is byte-identical to what the draft will bind.
    drafted = world.draft(STEWARD, incident)
    assert drafted.status_code == 201, drafted.text
    assert drafted.json()["ticket"]["body"] == preview["body"]


def test_panel_without_a_registered_connector_says_why() -> None:
    world = build(github=False)
    incident = world.seed()
    body = world.get(STEWARD, world.tickets(incident)).json()
    github = next(s for s in body["systems"] if s["system"] == "github_issues")
    assert github["available"] is False and github["reason"] == "tickets_github_disabled"
    assert body["preview"] is None


def test_draft_binds_the_exact_ticket_and_needs_a_second_person() -> None:
    world = build()
    incident = world.seed()
    response = world.draft(STEWARD, incident)
    assert response.status_code == 201, response.text
    view = response.json()["intent"]
    assert view["advisory"] is False
    assert view["requires_approval"] is True and view["self_approval_forbidden"] is True
    intent = view["intent"]
    assert intent["action_kind"] == "ticket_create"
    assert intent["target"]["entity_type"] == "incident"
    assert intent["target"]["canonical_id"].endswith(f":neurosphere:incident:{incident}")
    ops = {op["path"]: op["value"] for op in intent["proposed_diff"]["operations"]}
    assert ops["/ticket/repository"] == REPOSITORY
    assert ops["/ticket/body"] == response.json()["ticket"]["body"]
    assert "never deleted" in ops["/ticket/undo"]
    # Replay with the same key returns the same intent (200), nothing new.
    again = world.draft(STEWARD, incident)
    assert again.status_code == 200
    assert again.json()["intent"]["intent"]["intent_id"] == intent["intent_id"]


def test_a_second_ticket_needs_allow_additional() -> None:
    world = build()
    incident = world.seed()
    assert world.draft(STEWARD, incident).status_code == 201
    other = world.draft(STEWARD, incident, idempotency_key="ticket-request-0002")
    assert other.status_code == 409 and other.json()["reason"] == "ticket_exists"
    extra = world.draft(
        STEWARD, incident, idempotency_key="ticket-request-0002", allow_additional=True
    )
    assert extra.status_code == 201, extra.text


def test_servicenow_and_jira_are_refused_as_not_built() -> None:
    world = build()
    incident = world.seed()
    for system in ("servicenow", "jira"):
        response = world.draft(STEWARD, incident, system=system)
        assert response.status_code == 409, response.text
        assert response.json()["reason"] == "ticket_system_not_built"
        assert f"docs/connectors/verification/{system}.md" in response.json()["detail"]
    assert world.intents._docs == {}  # pyright: ignore[reportPrivateUsage]


def test_no_connector_means_no_draft() -> None:
    world = build(github=False)
    incident = world.seed()
    response = world.draft(STEWARD, incident)
    assert response.status_code == 409
    assert response.json()["reason"] == "tickets_github_disabled"


def test_the_generic_intent_route_cannot_draft_a_ticket() -> None:
    world = build()
    incident = world.seed()
    drafted = world.draft(STEWARD, incident).json()["intent"]["intent"]
    body = {
        "action_kind": "ticket_create",
        "target": drafted["target"],
        "target_version": drafted["target_version"],
        "proposed_diff": drafted["proposed_diff"],
        "idempotency_key": "ticket-generic-0001",
    }
    domain = drafted["target"]["canonical_id"]  # any value: refused before the domain matters
    del domain
    from authz.authz_helpers import FINANCE  # pyright: ignore[reportMissingImports]

    response = world.post(STEWARD, f"{ACTIONS}/domains/{FINANCE}/intents", body)
    assert response.status_code == 403, response.text
    assert response.json()["reason"] == "governed_route_required"


def test_entities_outside_scope_are_counted_not_listed() -> None:
    world = build()
    incident = world.seed(subject=OPS_AGENT)
    ticket = world.draft(STEWARD, incident).json()["ticket"]
    assert OPS_AGENT not in ticket["body"]
    assert ticket["entities_hidden"] == 1
    assert "1 affected entities are outside the requester's scope" in ticket["body"]


def test_a_secret_in_the_rule_name_refuses_the_draft_without_echo() -> None:
    world = build()
    secret = "Account" + "Key=" + "Q" * 30 + "z9=="
    incident = world.seed(name=f"Rule {secret}")
    response = world.draft(STEWARD, incident)
    assert response.status_code == 422, response.text
    assert response.json()["reason"] == "ticket_body_rejected"
    assert secret not in response.text
    assert secret not in world.audit_text()
    assert world.intents._docs == {}  # pyright: ignore[reportPrivateUsage]
    assert world.github.calls == []
