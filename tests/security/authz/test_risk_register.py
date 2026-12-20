"""ABAC negative suite and wording scan for the AI system register (PRP-127 item 7).

The suite world serves the real router table, so ``/api/v1/risk`` is mounted; this module installs
the register plane on each deployment (in-memory stores, the deployment's audit repository, an
in-memory catalog holding the world's agents, a HITL service whose reviewers hold catalog.curate
in finance). Every route gets a deny case per dimension:

=========================  ===================================================================
Dimension                  Expected refusal
=========================  ===================================================================
no role                    403, denial recorded, nothing written
permission missing         403 for a reader (viewer, analyst, auditor) on every manage route
wrong domain               403 for the operations steward on a finance path
wrong customer             401 for another tenant's token; 403 for another customer's domain
wrong cloud                403 for a Government domain on a Commercial deployment
expired assignment         403 once the steward assignment lapsed
=========================  ===================================================================

A record id of another domain answers 404 with a recorded ``not_found`` denial. The author of an
assessment cannot decide its review (the admin who drafts cannot approve). Customer prose (intended
use, answer notes, section narratives) never reaches an audit record, a log line or an error body.
Wording rule (GD-15): ``strings.ts``, the runbook and the OpenAPI descriptions pass
``scan_for_claims`` and a deny-list.
"""

from __future__ import annotations

import json
import logging
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

import pytest
from neurosphere_api.risk import RiskPlane, catalog_member_lookup, configure_risk_register
from neurosphere_contracts.actions.v1.actor import Actor
from neurosphere_core.auth.scope import (
    Permission,
    PolicyRoleAssignment,
    PrincipalPolicy,
    Role,
    principal_document_id,
)
from neurosphere_core.catalog.repo import InMemoryCatalogRepository
from neurosphere_core.catalog.repo.documents import parse_entity
from neurosphere_core.compliance.claims import scan_for_claims
from neurosphere_core.errors import ForbiddenError
from neurosphere_core.hitl import (
    DecisionLog,
    HitlService,
    InMemoryDecisionStore,
    InMemoryHitlStore,
    ReviewPolicyRegistry,
)
from neurosphere_core.risk import RiskRegisterReader, RiskRegisterService, in_memory_risk_stores

from .world import (
    AUDIENCE,
    TENANTS,
    Deployment,
    Who,
    World,
    at,
    build_world,
    dev_issuer,
    domain_id,
    principal_id_for,
    pseudonymizer,
    run,
)

ROOT: Final = Path(__file__).resolve().parents[3]
BASE: Final = "/api/v1/risk"
FIN: Final = "finance"
OPS: Final = "operations"
SYSTEM: Final = "claims"
OPS_SYSTEM: Final = "ops-system"
EXPIRES_IN: Final = 10.0
PROSE: Final = "Customer prose naming Jane Example"
ANSWER_IDS: Final = (
    "purpose-documented",
    "affects-people-decisions",
    "affects-external-people",
    "acts-without-approval",
    "human-review-of-outputs",
    "human-can-stop",
    "sensitive-data",
    "public-exposure",
)
DENY_LIST: Final = ("is high-risk", "classified as", "compliant", "certified")


def _object_id(customer: str, label: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"neurosphere-risk-suite/{customer}/{label}"))


def _extra_pid(customer: str, label: str) -> str:
    return pseudonymizer().principal_id(
        cloud="commercial",  # type: ignore[arg-type]
        customer_id=customer,
        tenant_id=TENANTS[customer],
        object_id=_object_id(customer, label),
        kind="user",
    )


def _agent(customer: str, domain: str, name: str) -> dict[str, Any]:
    raw = json.loads(
        (
            ROOT
            / "packages/contracts/schemas/catalog/v1/examples/valid"
            / "agent.minimal-and-typical.json"
        ).read_text(encoding="utf-8")
    )
    raw.update(
        id=f"commercial:{customer}:foundry:agent:{name}",
        domain_id=domain_id(customer, domain),
        customer_id=customer,
        current_version_id=None,
        external_agent_id=None,
        display_name=f"Agent {name}",
        attributes=None,
    )
    return raw


class Curators:
    """HITL authorizer: catalog.curate in finance for the given principals."""

    def __init__(self, principals: set[str]) -> None:
        self.principals = principals

    async def can_review(
        self, principal_id: str, customer_id: str, domain_id_: str, permission: Permission
    ) -> bool:
        return (
            permission == Permission.CATALOG_CURATE
            and domain_id_.endswith(":finance")
            and principal_id in self.principals
        )


@dataclass
class RiskDep:
    dep: Deployment
    service: RiskRegisterService
    hitl: HitlService
    etag: str
    assessment: dict[str, Any]

    def bearer(self, who: Who) -> dict[str, str]:
        return self.dep.bearer(who)

    def bearer_extra(self, label: str, *, customer: str | None = None) -> dict[str, str]:
        issuer = customer or self.dep.customer
        token = dev_issuer(issuer).mint(
            audience=AUDIENCE, object_id=_object_id(issuer, label), now=self.dep.clock.now
        )
        return {"Authorization": f"Bearer {token}"}

    def call(
        self,
        method: str,
        path: str,
        headers: dict[str, str],
        body: Any = None,
        etag: str | None = None,
    ) -> Any:
        extra = {"If-Match": etag} if etag else {}
        return self.dep.client.request(method, BASE + path, headers={**headers, **extra}, json=body)


def _who(customer: str, domain: str, role: Role) -> Who:
    return Who(customer, domain, role)


def _install(world: World, customer: str) -> RiskDep:
    dep = world[customer]
    fin = domain_id(customer, FIN)

    def put(label: str, *roles: PolicyRoleAssignment) -> None:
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

    put("no-role")
    put(
        "expired-steward",
        PolicyRoleAssignment(
            assignment_id="ra-risk-expired",
            role=Role.DOMAIN_STEWARD,
            domain_ids=(fin,),
            expires_at=at(EXPIRES_IN),
        ),
    )
    catalog = InMemoryCatalogRepository()
    seeder = dep.scope(_who(customer, FIN, Role.DOMAIN_STEWARD))
    ops_seeder = dep.scope(_who(customer, OPS, Role.DOMAIN_STEWARD))
    run(catalog.create_entity(seeder, parse_entity(_agent(customer, FIN, "fin-bot"))))
    run(catalog.create_entity(ops_seeder, parse_entity(_agent(customer, OPS, "ops-bot"))))
    admin_pid = principal_id_for(_who(customer, FIN, Role.ADMIN))
    steward_pid = principal_id_for(_who(customer, FIN, Role.DOMAIN_STEWARD))
    hitl = HitlService(
        InMemoryHitlStore(),
        DecisionLog(dep.audit_repo, InMemoryDecisionStore()),
        dep.audit_repo,
        ReviewPolicyRegistry(),
        Curators({admin_pid, steward_pid}),
    )
    stores = in_memory_risk_stores()

    def now() -> datetime:
        return datetime.fromtimestamp(dep.clock.now, UTC)

    service = RiskRegisterService(
        stores,
        dep.audit_repo,
        hitl,
        catalog_member_lookup(catalog),
        lambda: frozenset({"ac-2"}),
        clock=now,
    )
    configure_risk_register(
        dep.app, RiskPlane(service, RiskRegisterReader(stores, clock=now)), None
    )
    rd = RiskDep(dep=dep, service=service, hitl=hitl, etag="", assessment={})
    steward = rd.bearer(_who(customer, FIN, Role.DOMAIN_STEWARD))
    created = rd.call(
        "POST",
        f"/domains/{fin}/systems",
        steward,
        {
            "ai_system_id": SYSTEM,
            "display_name": "Claims",
            "member_ids": [f"commercial:{customer}:foundry:agent:fin-bot"],
            "intended_use": PROSE,
        },
    )
    assert created.status_code == 201, created.text
    rd.etag = created.json()["etag"]
    ops = rd.call(
        "POST",
        f"/domains/{domain_id(customer, OPS)}/systems",
        rd.bearer(_who(customer, OPS, Role.DOMAIN_STEWARD)),
        {
            "ai_system_id": OPS_SYSTEM,
            "display_name": "Ops",
            "member_ids": [f"commercial:{customer}:foundry:agent:ops-bot"],
        },
    )
    assert ops.status_code == 201, ops.text
    drafted = rd.call(
        "POST",
        f"/domains/{fin}/systems/{SYSTEM}/assessments",
        rd.bearer(_who(customer, FIN, Role.ADMIN)),
        {"sections": [{"section_id": "risks", "narrative": PROSE, "control_ids": ["ac-2"]}]},
    )
    assert drafted.status_code == 201, drafted.text
    rd.assessment = drafted.json()
    return rd


@pytest.fixture
def risk() -> dict[str, RiskDep]:
    world = build_world()
    return {c: _install(world, c) for c in ("contoso", "fabrikam")}


# -- the route table -------------------------------------------------------------------------


@dataclass(frozen=True)
class Route:
    method: str
    template: str
    manage: bool
    body: Any = None

    def path(self, domain: str, rd: RiskDep) -> str:
        return self.template.format(
            domain=domain,
            system=SYSTEM,
            aid=rd.assessment.get("assessment_id", "ia-missing"),
        )


_SYS = "/domains/{domain}/systems/{system}"
_VER = _SYS + "/assessments/{aid}/versions/1"
ROUTES: Final = (
    Route("GET", "/domains/{domain}/systems", False),
    Route(
        "POST",
        "/domains/{domain}/systems",
        True,
        {"ai_system_id": "x-new", "display_name": "X", "member_ids": ["commercial:c:f:agent:x"]},
    ),
    Route("GET", _SYS, False),
    Route("PUT", _SYS, True, {"display_name": "Y", "member_ids": ["commercial:c:f:agent:x"]}),
    Route("POST", _SYS + "/register", True, {}),
    Route("POST", _SYS + "/retire", True, {}),
    Route("GET", _SYS + "/determinations", False),
    Route(
        "POST",
        _SYS + "/determinations",
        True,
        {"tier": "high", "answers": [{"question_id": q, "answer": "unknown"} for q in ANSWER_IDS]},
    ),
    Route("GET", _SYS + "/assessments", False),
    Route("POST", _SYS + "/assessments", True, {"sections": []}),
    Route("GET", _VER, False),
    Route("PUT", _VER, True, {"sections": []}),
    Route("POST", _VER + "/submit", True, {}),
)
ROUTE_IDS: Final = [f"{r.method} {r.template}" for r in ROUTES]
MANAGE: Final = [r for r in ROUTES if r.manage]


def _denials(rd: RiskDep) -> int:
    return sum(1 for r in rd.dep.audit_records() if r.kind == "denied")


def _state(rd: RiskDep) -> Any:
    fin = domain_id(rd.dep.customer, FIN)
    stored = run(rd.service.stores.systems.get(rd.dep.customer, fin, SYSTEM))
    assert stored is not None
    return stored.system.model_dump(mode="json")


def _refused(rd: RiskDep, route: Route, headers: dict[str, str], domain: str) -> Any:
    before_state, before_denials = _state(rd), _denials(rd)
    response = rd.call(route.method, route.path(domain, rd), headers, route.body, rd.etag)
    assert _state(rd) == before_state, "a refused call changed the system"
    return response, _denials(rd) - before_denials


@pytest.mark.parametrize("route", ROUTES, ids=ROUTE_IDS)
def test_no_role_is_denied_and_recorded(risk: dict[str, RiskDep], route: Route) -> None:
    rd = risk["contoso"]
    response, denials = _refused(rd, route, rd.bearer_extra("no-role"), domain_id("contoso", FIN))
    assert response.status_code == 403, response.text
    assert denials >= 1


@pytest.mark.parametrize("route", MANAGE, ids=[f"{r.method} {r.template}" for r in MANAGE])
@pytest.mark.parametrize("role", [Role.VIEWER, Role.ANALYST, Role.SECURITY_AUDITOR])
def test_readers_cannot_manage(risk: dict[str, RiskDep], route: Route, role: Role) -> None:
    rd = risk["contoso"]
    response, denials = _refused(
        rd, route, rd.bearer(_who("contoso", FIN, role)), domain_id("contoso", FIN)
    )
    assert response.status_code == 403, response.text
    assert denials >= 1


@pytest.mark.parametrize("route", ROUTES, ids=ROUTE_IDS)
def test_wrong_domain_is_denied(risk: dict[str, RiskDep], route: Route) -> None:
    rd = risk["contoso"]
    ops_steward = rd.bearer(_who("contoso", OPS, Role.DOMAIN_STEWARD))
    response, _ = _refused(rd, route, ops_steward, domain_id("contoso", FIN))
    assert response.status_code == 403, response.text


@pytest.mark.parametrize("route", ROUTES, ids=ROUTE_IDS)
def test_wrong_customer_is_denied(risk: dict[str, RiskDep], route: Route) -> None:
    rd = risk["contoso"]
    foreign_token = rd.bearer_extra("no-role", customer="fabrikam")
    response, _ = _refused(rd, route, foreign_token, domain_id("contoso", FIN))
    assert response.status_code == 401, response.text
    steward = rd.bearer(_who("contoso", FIN, Role.DOMAIN_STEWARD))
    response, _ = _refused(rd, route, steward, domain_id("fabrikam", FIN))
    assert response.status_code == 403, response.text


@pytest.mark.parametrize("route", ROUTES, ids=ROUTE_IDS)
def test_wrong_cloud_is_denied(risk: dict[str, RiskDep], route: Route) -> None:
    rd = risk["contoso"]
    steward = rd.bearer(_who("contoso", FIN, Role.DOMAIN_STEWARD))
    response, _ = _refused(rd, route, steward, domain_id("contoso", FIN, "government"))
    assert response.status_code == 403, response.text


@pytest.mark.parametrize("route", ROUTES, ids=ROUTE_IDS)
def test_expired_assignment_is_denied(risk: dict[str, RiskDep], route: Route) -> None:
    rd = risk["contoso"]
    rd.dep.clock.advance(EXPIRES_IN + 1)
    response, _ = _refused(rd, route, rd.bearer_extra("expired-steward"), domain_id("contoso", FIN))
    assert response.status_code == 403, response.text


def test_an_id_of_another_domain_is_404_with_a_recorded_denial(risk: dict[str, RiskDep]) -> None:
    rd = risk["contoso"]
    steward = rd.bearer(_who("contoso", FIN, Role.DOMAIN_STEWARD))
    fin = domain_id("contoso", FIN)
    before = _denials(rd)
    response = rd.call("GET", f"/domains/{fin}/systems/{OPS_SYSTEM}", steward)
    assert response.status_code == 404
    missing = rd.call("GET", f"/domains/{fin}/systems/never-existed", steward)
    strip = {"instance", "correlation_id"}
    assert {k: v for k, v in response.json().items() if k not in strip} == {
        k: v for k, v in missing.json().items() if k not in strip
    }
    assert _denials(rd) - before == 2


def test_a_member_of_another_domain_is_not_visible(risk: dict[str, RiskDep]) -> None:
    rd = risk["contoso"]
    fin = domain_id("contoso", FIN)
    response = rd.call(
        "POST",
        f"/domains/{fin}/systems",
        rd.bearer(_who("contoso", FIN, Role.DOMAIN_STEWARD)),
        {
            "ai_system_id": "grab",
            "display_name": "Grab",
            "member_ids": ["commercial:contoso:foundry:agent:ops-bot"],
        },
    )
    assert response.status_code == 422
    assert response.json()["reason"] == "member_not_visible"


def test_the_admin_cannot_approve_an_assessment_it_authored(risk: dict[str, RiskDep]) -> None:
    rd = risk["contoso"]
    fin = domain_id("contoso", FIN)
    admin = _who("contoso", FIN, Role.ADMIN)
    a = rd.assessment
    path = f"/domains/{fin}/systems/{SYSTEM}/assessments/{a['assessment_id']}/versions/1/submit"
    submitted = rd.call("POST", path, rd.bearer(admin), {}, a["etag"])
    assert submitted.status_code == 200, submitted.text
    item_id = submitted.json()["review_item_id"]
    scope = rd.dep.scope(admin)
    contract = scope.to_contract()
    actor = Actor(
        principal_pseudonym=contract.principal.principal_pseudonym,
        principal_kind=contract.principal.principal_kind,
        on_behalf_of=None,
    )
    with pytest.raises(ForbiddenError) as refused:
        run(
            rd.hitl.decide(
                item_id,
                principal_id_for(admin),
                actor,
                "approved",
                "ok",
                None,
                datetime.fromtimestamp(rd.dep.clock.now, UTC),
                "corr-self",
                scope_hash=scope.scope_hash,
            )
        )
    assert refused.value.reason == "self_approval_forbidden"
    # And the steward of another domain cannot take the submit over: author only.
    other = rd.call(
        "POST",
        path,
        rd.bearer(_who("contoso", FIN, Role.DOMAIN_STEWARD)),
        {},
        a["etag"],
    )
    assert other.status_code in (403, 409)


def test_customer_prose_never_leaks(
    risk: dict[str, RiskDep], caplog: pytest.LogCaptureFixture
) -> None:
    rd = risk["contoso"]
    fin = domain_id("contoso", FIN)
    steward = rd.bearer(_who("contoso", FIN, Role.DOMAIN_STEWARD))
    caplog.set_level(logging.DEBUG)
    answers = [{"question_id": q, "answer": "unknown", "note": PROSE} for q in ANSWER_IDS]
    made = rd.call(
        "POST",
        f"/domains/{fin}/systems/{SYSTEM}/determinations",
        steward,
        {"tier": "minimal", "answers": answers},
        rd.etag,
    )
    assert made.status_code == 201, made.text
    # A failing write with prose in the body: the error body names no prose either.
    bad = rd.call(
        "POST",
        f"/domains/{fin}/systems",
        steward,
        {"ai_system_id": "Bad Id", "display_name": PROSE, "member_ids": [], "intended_use": PROSE},
    )
    assert bad.status_code == 422
    assert PROSE not in bad.text
    records = json.dumps([r.model_dump(mode="json") for r in rd.dep.audit_records()])
    assert PROSE not in records
    assert PROSE not in caplog.text


# -- wording rule (GD-15, criterion 3) --------------------------------------------------------


def _deny_hits(text: str) -> list[str]:
    lowered = text.lower()
    return [phrase for phrase in DENY_LIST if phrase in lowered]


def _risk_openapi_text(risk: dict[str, RiskDep]) -> str:
    schema = risk["contoso"].dep.app.openapi()
    out: list[str] = []

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                if key in ("description", "summary", "title") and isinstance(value, str):
                    out.append(value)
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk({p: v for p, v in schema["paths"].items() if p.startswith(BASE)})
    names = {
        "SystemView",
        "SystemDetailView",
        "SystemList",
        "DeterminationView",
        "AssessmentView",
        "QuestionnaireView",
    }
    walk({k: v for k, v in schema["components"]["schemas"].items() if k in names})
    return "\n".join(out)


@pytest.mark.parametrize(
    "source",
    ["frontend/src/features/risk/strings.ts", "docs/runbooks/risk-register.md", "openapi"],
)
def test_no_rendering_states_a_tier_or_compliance(risk: dict[str, RiskDep], source: str) -> None:
    if source == "openapi":
        text = _risk_openapi_text(risk)
    else:
        text = (ROOT / source).read_text(encoding="utf-8")
    assert text.strip(), source
    assert scan_for_claims(text) == [], source
    assert _deny_hits(text) == [], source
    if source.endswith("strings.ts"):
        # The one rendering of a tier names who recorded it and when.
        assert re.search(r"Recorded as \$\{.+\} by \$\{.+\} on \$\{.+\}", text)


def test_the_scan_catches_a_violation() -> None:
    assert scan_for_claims("This system is compliant.")
    assert _deny_hits("The system is high-risk") == ["is high-risk"]
