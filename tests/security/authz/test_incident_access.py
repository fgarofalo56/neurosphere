"""ABAC negative suite for incidents and alert rules (PRP-132 item 4, AC5).

The suite world serves the real router table, so ``/api/v1/incidents`` and
``/api/v1/admin/alert-rules`` are mounted; this module installs the incident service on each
deployment (in-memory stores, the deployment's audit repository, a grant-table assignee check)
and opens one incident per domain through the evaluator's own grouping path.

=========================  ===================================================================
Dimension                  Expected refusal
=========================  ===================================================================
no role                    403 on every route, denial recorded, nothing written
permission missing         403 for every reader and for Admin (GD-24) on every manage route
wrong domain               404 + recorded denial for the operations steward on a finance id
wrong customer             401 for another tenant's token; 404 for another customer's id
expired assignment         403 once the steward assignment lapsed
rules                      403 for a domain-level admin or steward (customer level only)
=========================  ===================================================================

The evaluator reads with a system caller, so the suite also pins that a source record of
another domain or customer never reaches an incident, and that a comment never reaches an audit
record.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Final

import pytest
from neurosphere_api.incidents import configure_incidents
from neurosphere_core.actions.permissions import GrantTablePermissionRechecker
from neurosphere_core.auth.scope import (
    PolicyRoleAssignment,
    PrincipalPolicy,
    Role,
    principal_document_id,
)
from neurosphere_core.incidents import (
    AlertSignal,
    build_rule,
    in_memory_incident_stores,
    open_or_append,
)
from neurosphere_core.incidents.service import IncidentService
from neurosphere_core.incidents.sources import make_signal

from .world import (
    AUDIENCE,
    TENANTS,
    Deployment,
    Who,
    at,
    build_world,
    dev_issuer,
    domain_id,
    pseudonymizer,
    run,
)

BASE: Final = "/api/v1/incidents"
RULES: Final = "/api/v1/admin/alert-rules"
FIN: Final = "finance"
OPS: Final = "operations"
EXPIRES_IN: Final = 10.0
NOTE: Final = "Customer note naming Jane Example"


def _object_id(customer: str, label: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"neurosphere-incident-suite/{customer}/{label}"))


def _extra_pid(customer: str, label: str) -> str:
    return pseudonymizer().principal_id(
        cloud="commercial",  # type: ignore[arg-type]
        customer_id=customer,
        tenant_id=TENANTS[customer],
        object_id=_object_id(customer, label),
        kind="user",
    )


def _rule(customer: str, domain: str) -> Any:
    return build_rule(
        {
            "display_name": "Violations",
            "domain_id": domain,
            "source": "policy_violation",
            "conditions": {"min_severity": "low", "count_threshold": 1, "window_minutes": 60},
            "on_match": "notify_and_open_incident",
            "enabled": True,
            "severity": "high",
            "cooldown_minutes": 15,
        },
        alert_rule_id="violations",
        version=1,
        cloud="commercial",
        customer_id=customer,
    )


@dataclass
class IncDep:
    dep: Deployment
    service: IncidentService
    ids: dict[str, str] = field(default_factory=dict)

    def bearer(self, who: Who) -> dict[str, str]:
        return self.dep.bearer(who)

    def bearer_extra(self, label: str, *, customer: str | None = None) -> dict[str, str]:
        issuer = customer or self.dep.customer
        token = dev_issuer(issuer).mint(
            audience=AUDIENCE, object_id=_object_id(issuer, label), now=self.dep.clock.now
        )
        return {"Authorization": f"Bearer {token}"}

    def call(
        self, method: str, path: str, headers: dict[str, str], body: Any = None, etag: str = '"x"'
    ) -> Any:
        return self.dep.client.request(
            method, path, headers={**headers, "If-Match": etag}, json=body
        )

    def denials(self) -> int:
        return sum(1 for r in self.dep.audit_records() if r.kind == "denied")

    def state(self) -> Any:
        out = []
        for domain in (FIN, OPS):
            found = run(
                self.service.stores.incidents.list_incidents(
                    self.dep.customer, domain_id(self.dep.customer, domain)
                )
            )
            out += [(s.incident.model_dump(mode="json"), s.etag) for s in found]
        return out


def _install(dep: Deployment) -> IncDep:
    customer = dep.customer
    fin = domain_id(customer, FIN)
    for label, roles in (
        ("no-role", ()),
        (
            "expired-steward",
            (
                PolicyRoleAssignment(
                    assignment_id="ra-inc-expired",
                    role=Role.DOMAIN_STEWARD,
                    domain_ids=(fin,),
                    expires_at=at(EXPIRES_IN),
                ),
            ),
        ),
    ):
        principal = _extra_pid(customer, label)
        dep.repo.put_principal(
            PrincipalPolicy(
                id=principal_document_id(principal),
                customer_id=customer,
                principal_id=principal,
                domain_memberships=(fin,),
                role_assignments=roles,
            )
        )

    def now() -> datetime:
        return datetime.fromtimestamp(dep.clock.now, UTC)

    stores = in_memory_incident_stores()
    service = IncidentService(
        stores, dep.audit_repo, assignees=GrantTablePermissionRechecker(), clock=now
    )
    configure_incidents(dep.app, service, None)
    inc = IncDep(dep=dep, service=service)
    for domain in (FIN, OPS):
        did = domain_id(customer, domain)
        subject = f"commercial:{customer}:foundry:agent:{domain}-bot"
        signal = AlertSignal(
            source="policy_violation",
            cloud="commercial",
            customer_id=customer,
            domain_id=did,
            subject_id=subject,
            severity="high",
            observed_at=now(),
            dedup_key=f"violation:{domain}",
            evidence=(("policy_violation", f"violation-{domain}"),),
            affected_entity_ids=(subject,),
        )
        outcome = run(
            open_or_append(stores.incidents, _rule(customer, did), subject, [signal], now())
        )
        assert outcome.stored is not None
        inc.ids[domain] = outcome.stored.incident.incident_id.root
    return inc


@pytest.fixture
def incidents() -> dict[str, IncDep]:
    world = build_world()
    return {c: _install(world[c]) for c in ("contoso", "fabrikam")}


@dataclass(frozen=True)
class Route:
    method: str
    template: str
    manage: bool
    body: Any = None

    def path(self, incident_id: str) -> str:
        return self.template.format(id=incident_id)


ROUTES: Final = (
    Route("GET", BASE, False),
    Route("GET", BASE + "/{id}", False),
    Route("POST", BASE + "/{id}/acknowledge", True),
    Route("POST", BASE + "/{id}/resolve", True),
    Route("POST", BASE + "/{id}/reopen", True),
    Route("POST", BASE + "/{id}/comment", True, {"text": NOTE}),
    Route(
        "POST",
        BASE + "/{id}/assign",
        True,
        {"owner_id": "commercial:contoso:entra:person:p-" + "1" * 64},
    ),
)
ROUTE_IDS: Final = [f"{r.method} {r.template}" for r in ROUTES]
MANAGE: Final = [r for r in ROUTES if r.manage]
RULE_ROUTES: Final = (
    Route("GET", RULES, False),
    Route("POST", RULES, True, {"alert_rule_id": "x"}),
    Route("GET", RULES + "/violations", False),
    Route("PUT", RULES + "/violations", True, {}),
    Route("POST", RULES + "/violations/disable", True),
)


def _refused(inc: IncDep, route: Route, headers: dict[str, str], incident_id: str) -> Any:
    before_state, before_denials = inc.state(), inc.denials()
    response = inc.call(route.method, route.path(incident_id), headers, route.body)
    assert inc.state() == before_state, "a refused call changed an incident"
    return response, inc.denials() - before_denials


@pytest.mark.parametrize("route", ROUTES, ids=ROUTE_IDS)
def test_no_role_is_denied_and_recorded(incidents: dict[str, IncDep], route: Route) -> None:
    inc = incidents["contoso"]
    response, denials = _refused(inc, route, inc.bearer_extra("no-role"), inc.ids[FIN])
    assert response.status_code == 403, response.text
    assert denials >= 1


@pytest.mark.parametrize("route", MANAGE, ids=[f"{r.method} {r.template}" for r in MANAGE])
@pytest.mark.parametrize("role", [Role.VIEWER, Role.ANALYST, Role.SECURITY_AUDITOR, Role.ADMIN])
def test_readers_and_admin_cannot_manage(
    incidents: dict[str, IncDep], route: Route, role: Role
) -> None:
    inc = incidents["contoso"]
    response, denials = _refused(inc, route, inc.bearer(Who("contoso", FIN, role)), inc.ids[FIN])
    assert response.status_code == 403, response.text
    assert denials >= 1


@pytest.mark.parametrize("route", ROUTES[1:], ids=ROUTE_IDS[1:])
def test_wrong_domain_is_404_with_a_recorded_denial(
    incidents: dict[str, IncDep], route: Route
) -> None:
    inc = incidents["contoso"]
    ops_steward = inc.bearer(Who("contoso", OPS, Role.DOMAIN_STEWARD))
    response, denials = _refused(inc, route, ops_steward, inc.ids[FIN])
    assert response.status_code == 404, response.text
    assert response.json()["reason"] == "incident_not_found"
    assert denials >= 1


def test_the_list_only_shows_the_callers_domains(incidents: dict[str, IncDep]) -> None:
    inc = incidents["contoso"]
    listed = inc.call("GET", BASE, inc.bearer(Who("contoso", OPS, Role.VIEWER)))
    assert [i["incident_id"] for i in listed.json()["items"]] == [inc.ids[OPS]]
    forced = inc.call(
        "GET",
        BASE + "?domain_id=" + domain_id("contoso", FIN),
        inc.bearer(Who("contoso", OPS, Role.VIEWER)),
    )
    assert forced.status_code == 403


@pytest.mark.parametrize("route", ROUTES[1:], ids=ROUTE_IDS[1:])
def test_wrong_customer_is_denied(incidents: dict[str, IncDep], route: Route) -> None:
    inc = incidents["contoso"]
    foreign_token = inc.bearer_extra("no-role", customer="fabrikam")
    response, _ = _refused(inc, route, foreign_token, inc.ids[FIN])
    assert response.status_code == 401, response.text
    steward = inc.bearer(Who("contoso", FIN, Role.DOMAIN_STEWARD))
    other = incidents["fabrikam"].ids[FIN]
    if other != inc.ids[FIN]:
        response, _ = _refused(inc, route, steward, other)
        assert response.status_code == 404, response.text


@pytest.mark.parametrize("route", MANAGE, ids=[f"{r.method} {r.template}" for r in MANAGE])
def test_expired_assignment_is_denied(incidents: dict[str, IncDep], route: Route) -> None:
    inc = incidents["contoso"]
    inc.dep.clock.advance(EXPIRES_IN + 1)
    response, _ = _refused(inc, route, inc.bearer_extra("expired-steward"), inc.ids[FIN])
    assert response.status_code == 403, response.text


@pytest.mark.parametrize(
    "route", RULE_ROUTES, ids=[f"{r.method} {r.template}" for r in RULE_ROUTES]
)
@pytest.mark.parametrize("role", [Role.ADMIN, Role.DOMAIN_STEWARD, Role.VIEWER])
def test_rules_need_customer_level_config_manage(
    incidents: dict[str, IncDep], route: Route, role: Role
) -> None:
    inc = incidents["contoso"]
    before = len(inc.dep.recorder.attempts)
    response = inc.call(
        route.method, route.path(""), inc.bearer(Who("contoso", FIN, role)), route.body
    )
    assert response.status_code == 403, response.text
    assert len(inc.dep.recorder.attempts) > before


def test_a_comment_never_reaches_an_audit_record(incidents: dict[str, IncDep]) -> None:
    inc = incidents["contoso"]
    steward = inc.bearer(Who("contoso", FIN, Role.DOMAIN_STEWARD))
    detail = inc.call("GET", f"{BASE}/{inc.ids[FIN]}", steward)
    etag = detail.headers["ETag"]
    done = inc.call("POST", f"{BASE}/{inc.ids[FIN]}/comment", steward, {"text": NOTE}, etag)
    assert done.status_code == 200, done.text
    dumped = " ".join(r.model_dump_json() for r in inc.dep.audit_records())
    assert NOTE not in dumped and "incident.comment" in dumped


def test_a_system_read_never_crosses_domain_or_customer() -> None:
    """The evaluator's sources read with a system caller: every record is re-checked."""
    rule = _rule("contoso", domain_id("contoso", FIN))
    now = datetime(2026, 12, 1, tzinfo=UTC)
    for cloud, customer, domain, subject in (
        ("commercial", "contoso", domain_id("contoso", OPS), "commercial:contoso:f:agent:a"),
        ("commercial", "fabrikam", domain_id("fabrikam", FIN), "commercial:fabrikam:f:agent:a"),
        (
            "government",
            "contoso",
            domain_id("contoso", FIN, "government"),
            "government:contoso:f:agent:a",
        ),
        ("commercial", "contoso", domain_id("contoso", FIN), "commercial:fabrikam:f:agent:a"),
    ):
        assert (
            make_signal(
                rule,
                cloud=cloud,
                customer_id=customer,
                domain_id=domain,
                subject_id=subject,
                severity="high",
                observed_at=now,
                dedup_key="k",
                evidence=[("policy_violation", "v")],
            )
            is None
        )
    kept = make_signal(
        rule,
        cloud="commercial",
        customer_id="contoso",
        domain_id=domain_id("contoso", FIN),
        subject_id="commercial:contoso:f:agent:a",
        severity="high",
        observed_at=now,
        dedup_key="k",
        evidence=[("policy_violation", "v")],
    )
    assert kept is not None and kept.domain_id == domain_id("contoso", FIN)
