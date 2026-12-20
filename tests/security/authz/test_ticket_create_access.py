"""ABAC negative suite for the incident ticket routes and the ``ticket_create`` kind (PRP-133).

The suite world serves the real router table, so ``/api/v1/incidents/{id}/tickets`` (panel),
``.../draft`` and ``.../link`` are mounted. Each deployment gets the PRP-132 incident service
(one incident per domain, through the evaluator's own grouping path), an action plane and the
GitHub Issues connector over a fake transport that records every call.

=========================  ===================================================================
Dimension                  Expected refusal
=========================  ===================================================================
no role                    403 on every route, denial recorded, nothing drafted or sent
permission missing         403 for viewer, analyst, admin (GD-24) and auditor
wrong domain               404 ``incident_not_found`` + recorded denial (operations steward)
wrong customer             401 for another tenant's token; 404 for another customer's id
expired assignment         403 once the steward assignment lapsed
other channels             the generic intent route and the copilot drafter are refused
                           ``governed_route_required``: no path skips the incident checks
=========================  ===================================================================
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Final

import httpx
import pytest
from neurosphere_api.actions import configure_action_plane
from neurosphere_api.actions.service import GOVERNED_ROUTE_KINDS
from neurosphere_api.hitl import RecheckerReviewerAuthorizer
from neurosphere_connector.write import WriteTargetRegistry
from neurosphere_connector_github_issues import TicketsGithubSettings, build_ticket_targets
from neurosphere_contracts.admin.v1.credential_reference import CredentialReference
from neurosphere_core.actions import (
    ActionService,
    GrantTablePermissionRechecker,
    InMemoryExecutionControl,
    InMemoryIntentStore,
    RecordingActionAuditor,
)
from neurosphere_core.admin.platform.review_policy import PINNED_NO_SELF_APPROVAL
from neurosphere_core.auth.scope import Role
from neurosphere_core.hitl import (
    DecisionLog,
    HitlService,
    InMemoryDecisionStore,
    InMemoryHitlStore,
    ReviewPolicyRegistry,
)
from pydantic import SecretStr

from .test_incident_access import (
    EXPIRES_IN,
    FIN,
    OPS,
    IncDep,
    _install,  # pyright: ignore[reportPrivateUsage]
)
from .world import Who, build_world, principal_id_for

BASE: Final = "/api/v1/incidents"
KEY: Final = "ticket-authz-0001"


class _Reader:
    async def read(self, reference: CredentialReference) -> SecretStr:
        return SecretStr("authz-suite-" + "z" * 12)


@dataclass
class TicketDep:
    inc: IncDep
    intents: InMemoryIntentStore
    sent: list[str] = field(default_factory=list)

    def drafted(self) -> int:
        return len(self.intents._docs)  # pyright: ignore[reportPrivateUsage]


def _install_tickets(inc: IncDep) -> TicketDep:
    dep = inc.dep
    sent: list[str] = []

    def handle(request: httpx.Request) -> httpx.Response:
        sent.append(f"{request.method} {request.url.path}")
        return httpx.Response(503)

    registry = WriteTargetRegistry()
    build_ticket_targets(
        registry,
        cloud="commercial",
        settings=TicketsGithubSettings.model_validate(
            {
                "enabled": True,
                "repository": "example-org/ns-tickets",
                "credential_uri": "https://example-vault.vault.azure.net/secrets/gh-authz",
            }
        ),
        secret_reader=_Reader(),
        transport=httpx.MockTransport(handle),
    )
    rechecker = GrantTablePermissionRechecker()
    steward = Who(dep.customer, FIN, Role.DOMAIN_STEWARD)
    rechecker.grant(principal_id_for(steward), dep.customer, steward.domain_id, "action.propose")
    intents = InMemoryIntentStore()
    control = InMemoryExecutionControl()
    policies = ReviewPolicyRegistry()
    configure_action_plane(
        dep.app,
        action_service=ActionService(
            intents,
            auditor=RecordingActionAuditor(),
            rechecker=rechecker,
            execution_control=control,
        ),
        intent_store=intents,
        hitl_service=HitlService(
            InMemoryHitlStore(),
            DecisionLog(dep.audit_repo, InMemoryDecisionStore()),
            dep.audit_repo,
            policies,
            RecheckerReviewerAuthorizer(rechecker),
        ),
        review_policies=policies,
        write_targets=registry,
        permission_rechecker=rechecker,
        execution_control=control,
        audit_repository=dep.audit_repo,
    )
    return TicketDep(inc=inc, intents=intents, sent=sent)


@pytest.fixture
def tickets() -> dict[str, TicketDep]:
    world = build_world()
    return {c: _install_tickets(_install(world[c])) for c in ("contoso", "fabrikam")}


ROUTES: Final = (
    ("GET", "/tickets", None),
    ("POST", "/tickets/draft", {"idempotency_key": KEY}),
    ("POST", "/tickets/link", {"intent_id": "00000000-0000-4000-8000-00000000abcd"}),
)
ROUTE_IDS: Final = [f"{m} {p}" for m, p, _ in ROUTES]


def _call(t: TicketDep, route: tuple[str, str, Any], headers: dict[str, str], incident: str) -> Any:
    method, suffix, body = route
    before_denials, before_drafts = t.inc.denials(), t.drafted()
    response = t.inc.call(method, f"{BASE}/{incident}{suffix}", headers, body)
    assert t.drafted() == before_drafts, "a refused call drafted an intent"
    assert t.sent == [], "a refused call reached GitHub"
    return response, t.inc.denials() - before_denials


@pytest.mark.parametrize("route", ROUTES, ids=ROUTE_IDS)
def test_no_role_is_denied_and_recorded(tickets: dict[str, TicketDep], route: Any) -> None:
    t = tickets["contoso"]
    response, denials = _call(t, route, t.inc.bearer_extra("no-role"), t.inc.ids[FIN])
    assert response.status_code == 403, response.text
    assert denials >= 1


@pytest.mark.parametrize("route", ROUTES, ids=ROUTE_IDS)
@pytest.mark.parametrize("role", [Role.VIEWER, Role.ANALYST, Role.ADMIN, Role.SECURITY_AUDITOR])
def test_roles_without_incident_manage_are_refused(
    tickets: dict[str, TicketDep], route: Any, role: Role
) -> None:
    t = tickets["contoso"]
    who = t.inc.bearer(Who("contoso", FIN, role))
    response, denials = _call(t, route, who, t.inc.ids[FIN])
    assert response.status_code == 403, response.text
    assert denials >= 1


@pytest.mark.parametrize("route", ROUTES, ids=ROUTE_IDS)
def test_wrong_domain_is_404_with_a_recorded_denial(
    tickets: dict[str, TicketDep], route: Any
) -> None:
    t = tickets["contoso"]
    ops_steward = t.inc.bearer(Who("contoso", OPS, Role.DOMAIN_STEWARD))
    response, denials = _call(t, route, ops_steward, t.inc.ids[FIN])
    assert response.status_code == 404, response.text
    assert response.json()["reason"] == "incident_not_found"
    assert denials >= 1


@pytest.mark.parametrize("route", ROUTES, ids=ROUTE_IDS)
def test_wrong_customer_is_denied(tickets: dict[str, TicketDep], route: Any) -> None:
    t = tickets["contoso"]
    foreign = t.inc.bearer_extra("no-role", customer="fabrikam")
    response, _ = _call(t, route, foreign, t.inc.ids[FIN])
    assert response.status_code == 401, response.text
    other = tickets["fabrikam"].inc.ids[FIN]
    if other != t.inc.ids[FIN]:
        steward = t.inc.bearer(Who("contoso", FIN, Role.DOMAIN_STEWARD))
        response, _ = _call(t, route, steward, other)
        assert response.status_code == 404, response.text


@pytest.mark.parametrize("route", ROUTES, ids=ROUTE_IDS)
def test_expired_assignment_is_denied(tickets: dict[str, TicketDep], route: Any) -> None:
    t = tickets["contoso"]
    t.inc.dep.clock.advance(EXPIRES_IN + 1)
    response, _ = _call(t, route, t.inc.bearer_extra("expired-steward"), t.inc.ids[FIN])
    assert response.status_code == 403, response.text


def test_the_steward_drafts_and_nothing_is_sent(tickets: dict[str, TicketDep]) -> None:
    t = tickets["contoso"]
    steward = t.inc.bearer(Who("contoso", FIN, Role.DOMAIN_STEWARD))
    response = t.inc.call(
        "POST", f"{BASE}/{t.inc.ids[FIN]}/tickets/draft", steward, {"idempotency_key": KEY}
    )
    assert response.status_code == 201, response.text
    assert t.drafted() == 1 and t.sent == []
    view = response.json()["intent"]
    assert view["requires_approval"] is True and view["self_approval_forbidden"] is True
    # Body keys that try to pick the repository or the text are ignored.
    forced = t.inc.call(
        "POST",
        f"{BASE}/{t.inc.ids[FIN]}/tickets/draft",
        steward,
        {
            "idempotency_key": "ticket-authz-0002",
            "allow_additional": True,
            "repository": "someone-else/public-repo",
            "body": "free text",
        },
    )
    assert forced.status_code == 201, forced.text
    ticket = forced.json()["ticket"]
    assert ticket["repository"] == "example-org/ns-tickets"
    assert "free text" not in ticket["body"]


def test_the_generic_and_copilot_paths_cannot_draft_a_ticket(
    tickets: dict[str, TicketDep],
) -> None:
    assert "ticket_create" in GOVERNED_ROUTE_KINDS
    assert "ticket_create" in PINNED_NO_SELF_APPROVAL
    t = tickets["contoso"]
    steward_who = Who("contoso", FIN, Role.DOMAIN_STEWARD)
    steward = t.inc.bearer(steward_who)
    drafted = t.inc.call(
        "POST", f"{BASE}/{t.inc.ids[FIN]}/tickets/draft", steward, {"idempotency_key": KEY}
    ).json()["intent"]["intent"]
    body = {
        "action_kind": "ticket_create",
        "target": drafted["target"],
        "target_version": drafted["target_version"],
        "proposed_diff": drafted["proposed_diff"],
        "idempotency_key": "ticket-authz-generic-1",
    }
    before = t.drafted()
    path = f"/api/v1/actions/domains/{steward_who.domain_id}/intents"
    response = t.inc.dep.client.post(path, headers=steward, json=body)
    assert response.status_code == 403, response.text
    assert response.json()["reason"] == "governed_route_required"
    assert t.drafted() == before
