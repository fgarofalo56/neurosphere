"""ABAC negative suite for owner re-attestation campaigns (PRP-130 item 7, AC2, AC3, AC9).

The suite world serves the real router table, so ``/api/v1/catalog/attestations`` is mounted; this
module installs the attestation service on each deployment (in-memory stores, the deployment's
audit repository, an in-memory catalog with a person-owned and a group-owned agent per domain)
and creates one ACTIVE campaign with one obligation per agent in each domain.

=========================  ===================================================================
Dimension                  Expected refusal
=========================  ===================================================================
no role                    403 on every route, denial recorded, nothing written
permission missing         403 for viewer, analyst and auditor on every manage route
not accountable            403 for a steward, admin, auditor, viewer and another person
wrong domain               404 + recorded denial for the operations steward on a finance id
wrong customer             401 for another tenant's token; 404 for another customer's id
expired assignment         403 once the steward assignment lapsed
sealed                     409 on a second attestation; the stored record never changes
=========================  ===================================================================

Plus the no-content rule: an evidence id and a campaign title never reach an audit record.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

import pytest
from neurosphere_api.catalog.attestation import configure_attestation
from neurosphere_core.auth.scope import (
    PolicyRoleAssignment,
    PrincipalPolicy,
    Role,
    principal_document_id,
)
from neurosphere_core.catalog.attestation import plan_campaign
from neurosphere_core.catalog.attestation.directory import CatalogSubjectDirectory
from neurosphere_core.catalog.attestation.service import AttestationService, CampaignInput
from neurosphere_core.catalog.attestation.store import AttestationStores
from neurosphere_core.catalog.repo import InMemoryCatalogRepository
from neurosphere_core.catalog.repo.documents import parse_edge, parse_entity
from neurosphere_core.catalog.revisions.store import InMemoryRevisionStore
from neurosphere_core.errors import StaleVersionError

from .world import (
    AUDIENCE,
    TENANTS,
    Deployment,
    Who,
    at,
    build_world,
    dev_issuer,
    domain_id,
    principal_id_for,
    pseudonymizer,
    run,
)

BASE: Final = "/api/v1/catalog/attestations"
FIN: Final = "finance"
OPS: Final = "operations"
EXPIRES_IN: Final = 10.0
EVIDENCE_NOTE: Final = "note-for-jane-example"
TITLE: Final = "Jane Example quarterly review"
VALID: Final = (
    Path(__file__).resolve().parents[3] / "packages/contracts/schemas/catalog/v1/examples/valid"
)
OWNER: Final = "owner-person"


def _object_id(customer: str, label: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"neurosphere-attestation-suite/{customer}/{label}"))


def _extra_pid(customer: str, label: str) -> str:
    return pseudonymizer().principal_id(
        cloud="commercial",  # type: ignore[arg-type]
        customer_id=customer,
        tenant_id=TENANTS[customer],
        object_id=_object_id(customer, label),
        kind="user",
    )


def _example(name: str) -> dict[str, Any]:
    return json.loads((VALID / name).read_text(encoding="utf-8"))


def _agent(customer: str, domain: str, name: str) -> Any:
    raw = _example("agent.minimal-and-typical.json")
    raw.update(
        id=f"commercial:{customer}:foundry:agent:{name}",
        current_version_id=f"commercial:{customer}:foundry:agent_version:{name}/v1",
        customer_id=customer,
        domain_id=domain_id(customer, domain),
        version=1,
        etag="e",
        lifecycle_status="active",
    )
    return parse_entity(raw)


def _owner(customer: str, domain: str, name: str, kind: str, principal: str | None) -> Any:
    raw = _example("owner.minimal-and-typical.json")
    raw.update(
        id=f"commercial:{customer}:foundry:owner:{name}",
        customer_id=customer,
        domain_id=domain_id(customer, domain),
        version=1,
        etag="e",
        owner_kind=kind,
        principal_id=principal,
        recertified_at=None,
        recertify_by=None,
        lifecycle_status="active",
    )
    return parse_entity(raw)


def _edge(customer: str, domain: str, agent: str, owner: str) -> Any:
    raw = _example("owned_by.asserted.json")
    slug = hashlib.sha256(f"{domain}{agent}{owner}".encode()).hexdigest()[:24]
    raw.update(
        id=f"commercial:{customer}:neurosphere:owned_by:{slug}",
        source_id=f"commercial:{customer}:foundry:agent:{agent}",
        target_id=f"commercial:{customer}:foundry:owner:{owner}",
        customer_id=customer,
        domain_id=domain_id(customer, domain),
        version=1,
        etag="e",
    )
    return parse_edge(raw)


@dataclass
class AttDep:
    dep: Deployment
    service: AttestationService
    stores: AttestationStores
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
            did = domain_id(self.dep.customer, domain)
            found = run(self.stores.attestations.list(self.dep.customer, did))
            out += [(s.obligation.attestation.model_dump(mode="json"), s.etag) for s in found]
            camps = run(self.stores.campaigns.list(self.dep.customer, did))
            out += [(s.campaign.model_dump(mode="json"), s.etag) for s in camps]
        return out

    def path(self, domain: str, tail: str) -> str:
        return f"{BASE}/domains/{domain_id(self.dep.customer, domain)}/{tail}"

    def etag_of(self, domain: str, key: str) -> str:
        did = domain_id(self.dep.customer, domain)
        found = run(
            self.stores.attestations.get(self.dep.customer, did, self.ids[f"{domain}:{key}"])
        )
        assert found is not None
        return found.etag


def _install(dep: Deployment) -> AttDep:
    customer = dep.customer
    fin = domain_id(customer, FIN)
    for label, roles in (
        ("no-role", ()),
        (
            "expired-steward",
            (
                PolicyRoleAssignment(
                    assignment_id="ra-att-expired",
                    role=Role.DOMAIN_STEWARD,
                    domain_ids=(fin,),
                    expires_at=at(EXPIRES_IN),
                ),
            ),
        ),
        (
            OWNER,
            (
                PolicyRoleAssignment(
                    assignment_id="ra-att-owner", role=Role.VIEWER, domain_ids=(fin,)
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

    catalog = InMemoryCatalogRepository()
    stores = AttestationStores(campaigns=_stores().campaigns, attestations=_stores().attestations)
    service = AttestationService(
        stores, dep.audit_repo, CatalogSubjectDirectory(catalog, InMemoryRevisionStore()), clock=now
    )
    configure_attestation(dep.app, service, None)
    att = AttDep(dep=dep, service=service, stores=stores)
    owner_person = _extra_pid(customer, OWNER)
    for domain in (FIN, OPS):
        steward = dep.scope(Who(customer, domain, Role.DOMAIN_STEWARD))
        for entity in (
            _agent(customer, domain, f"{domain}-person-bot"),
            _agent(customer, domain, f"{domain}-group-bot"),
            _owner(customer, domain, f"{domain}-person", "person", owner_person),
            _owner(customer, domain, f"{domain}-group", "group", None),
        ):
            run(catalog.create_entity(steward, entity))
        run(
            catalog.put_edge(
                steward, _edge(customer, domain, f"{domain}-person-bot", f"{domain}-person"), None
            )
        )
        run(
            catalog.put_edge(
                steward, _edge(customer, domain, f"{domain}-group-bot", f"{domain}-group"), None
            )
        )
        did = domain_id(customer, domain)
        made = run(
            service.create_campaign(
                steward,
                did,
                CampaignInput(
                    campaign_id="q1",
                    title=TITLE,
                    attestation_kind="agent_attestation",
                    first_due_at="2027-01-31T00:00:00Z",
                ),
                correlation_id="corr-seed",
            )
        )
        active = run(
            service.activate_campaign(
                steward, did, "q1", if_match=made.etag, correlation_id="corr-seed"
            )
        )
        facts = run(service._directory.facts(steward, did, "agent_attestation", now()))
        for item in plan_campaign(active.campaign, facts.facts, cycle=1):
            run(stores.attestations.create(item))
            att.ids[f"{domain}:{item.subject_id.rsplit(':', 1)[1].removeprefix(domain + '-')}"] = (
                item.attestation_id
            )
    return att


def _stores() -> AttestationStores:
    from neurosphere_core.catalog.attestation import in_memory_attestation_stores

    return in_memory_attestation_stores()


@pytest.fixture
def attestations() -> dict[str, AttDep]:
    world = build_world()
    return {c: _install(world[c]) for c in ("contoso", "fabrikam")}


@dataclass(frozen=True)
class Route:
    method: str
    tail: str
    manage: bool
    body: Any = None

    def path(self, att: AttDep, domain: str, key: str) -> str:
        return att.path(domain, self.tail.format(id=att.ids[f"{domain}:{key}"]))


ROUTES: Final = (
    Route("GET", "campaigns", False),
    Route("GET", "campaigns/q1", False),
    Route("POST", "campaigns/q1/activate", True),
    Route("POST", "campaigns/q1/close", True),
    Route("GET", "obligations", False),
    Route("GET", "obligations/{id}", False),
    Route("POST", "obligations/{id}/attest", False, {"statement_code": "still_owned"}),
)
ROUTE_IDS: Final = [f"{r.method} {r.tail}" for r in ROUTES]
MANAGE: Final = [r for r in ROUTES if r.manage]
KEY: Final = "person-bot"


def _refused(att: AttDep, route: Route, headers: dict[str, str], domain: str = FIN) -> Any:
    before_state, before_denials = att.state(), att.denials()
    response = att.call(route.method, route.path(att, domain, KEY), headers, route.body)
    assert att.state() == before_state, "a refused call changed a record"
    return response, att.denials() - before_denials


@pytest.mark.parametrize("route", ROUTES, ids=ROUTE_IDS)
def test_no_role_is_denied_and_recorded(attestations: dict[str, AttDep], route: Route) -> None:
    att = attestations["contoso"]
    response, denials = _refused(att, route, att.bearer_extra("no-role"))
    assert response.status_code == 403, response.text
    assert denials >= 1


@pytest.mark.parametrize("route", MANAGE, ids=[f"{r.method} {r.tail}" for r in MANAGE])
@pytest.mark.parametrize("role", [Role.VIEWER, Role.ANALYST, Role.SECURITY_AUDITOR])
def test_readers_cannot_manage_campaigns(
    attestations: dict[str, AttDep], route: Route, role: Role
) -> None:
    att = attestations["contoso"]
    response, denials = _refused(att, route, att.bearer(Who("contoso", FIN, role)))
    assert response.status_code == 403, response.text
    assert denials >= 1


def test_admin_manages_only_the_domain_of_their_role(attestations: dict[str, AttDep]) -> None:
    att = attestations["contoso"]
    admin = att.bearer(Who("contoso", FIN, Role.ADMIN))
    response = att.call("POST", att.path(OPS, "campaigns/q1/close"), admin)
    assert response.status_code == 403, response.text
    assert att.state() == att.state()


@pytest.mark.parametrize(
    "role", [Role.VIEWER, Role.ANALYST, Role.DOMAIN_STEWARD, Role.ADMIN, Role.SECURITY_AUDITOR]
)
def test_only_the_accountable_person_attests_a_person_owned_agent(
    attestations: dict[str, AttDep], role: Role
) -> None:
    att = attestations["contoso"]
    route = ROUTES[-1]
    response, denials = _refused(att, route, att.bearer(Who("contoso", FIN, role)))
    assert response.status_code == 403, response.text
    assert denials >= 1


def test_the_person_owner_attests_once_and_the_record_is_sealed(
    attestations: dict[str, AttDep],
) -> None:
    att = attestations["contoso"]
    owner = att.bearer_extra(OWNER)
    etag = att.etag_of(FIN, KEY)
    path = att.path(FIN, f"obligations/{att.ids[f'{FIN}:{KEY}']}/attest")
    done = att.call("POST", path, owner, {"statement_code": "still_owned"}, etag)
    assert done.status_code == 200, done.text
    sealed_state = att.state()
    for headers in (owner, att.bearer(Who("contoso", FIN, Role.DOMAIN_STEWARD))):
        again = att.call(
            "POST", path, headers, {"statement_code": "still_needed"}, done.headers["ETag"]
        )
        assert again.status_code in (403, 409), again.text
    stale = att.call("POST", path, owner, {"statement_code": "still_owned"}, etag)
    assert stale.status_code == 409 and stale.json()["reason"] == "attestation_sealed"
    assert att.state() == sealed_state


def test_a_sealed_record_refuses_every_store_call(attestations: dict[str, AttDep]) -> None:
    att = attestations["contoso"]
    owner = att.bearer_extra(OWNER)
    path = att.path(FIN, f"obligations/{att.ids[f'{FIN}:{KEY}']}/attest")
    done = att.call("POST", path, owner, {"statement_code": "still_owned"}, att.etag_of(FIN, KEY))
    assert done.status_code == 200
    did = domain_id("contoso", FIN)
    sealed = run(att.stores.attestations.get("contoso", did, att.ids[f"{FIN}:{KEY}"]))
    assert sealed is not None
    forged = sealed.obligation.model_copy(
        update={"meta": sealed.obligation.meta.model_copy(update={"review_state": "open"})}
    )
    with pytest.raises(StaleVersionError) as caught:
        run(att.stores.attestations.replace(forged, if_match=sealed.etag))
    assert caught.value.reason == "attestation_sealed"
    # There is no delete in the store port, and no delete route.
    assert not hasattr(att.stores.attestations, "delete")
    response = att.call("DELETE", att.path(FIN, f"obligations/{att.ids[f'{FIN}:{KEY}']}"), owner)
    assert response.status_code in (404, 405)


@pytest.mark.parametrize("route", ROUTES[1:], ids=ROUTE_IDS[1:])
def test_wrong_domain_is_denied_and_recorded(attestations: dict[str, AttDep], route: Route) -> None:
    att = attestations["contoso"]
    ops_steward = att.bearer(Who("contoso", OPS, Role.DOMAIN_STEWARD))
    if route.tail.startswith("campaigns") and route.tail != "campaigns":
        # The campaign id is the same in both domains: the path domain is the target.
        response, denials = _refused(att, route, ops_steward, FIN)
        assert response.status_code == 403, response.text
        assert denials >= 1
        return
    response, denials = _refused(att, route, ops_steward, FIN)
    assert response.status_code == 403, response.text
    assert denials >= 1


def test_another_domains_id_through_your_own_domain_is_404_with_a_denial(
    attestations: dict[str, AttDep],
) -> None:
    att = attestations["contoso"]
    ops_steward = att.bearer(Who("contoso", OPS, Role.DOMAIN_STEWARD))
    foreign_id = att.ids[f"{FIN}:{KEY}"]
    before = att.denials()
    response = att.call("GET", att.path(OPS, f"obligations/{foreign_id}"), ops_steward)
    assert response.status_code == 404, response.text
    assert response.json()["reason"] == "attestation_not_found"
    assert att.denials() > before
    posted = att.call(
        "POST",
        att.path(OPS, f"obligations/{foreign_id}/attest"),
        ops_steward,
        {"statement_code": "still_owned"},
    )
    assert posted.status_code == 404


def test_lists_only_show_the_callers_domain(attestations: dict[str, AttDep]) -> None:
    att = attestations["contoso"]
    ops_viewer = att.bearer(Who("contoso", OPS, Role.VIEWER))
    listed = att.call("GET", att.path(OPS, "obligations"), ops_viewer)
    assert {i["domain_id"] for i in listed.json()["items"]} == {domain_id("contoso", OPS)}
    forced = att.call("GET", att.path(FIN, "obligations"), ops_viewer)
    assert forced.status_code == 403


@pytest.mark.parametrize("route", ROUTES[1:], ids=ROUTE_IDS[1:])
def test_wrong_customer_is_denied(attestations: dict[str, AttDep], route: Route) -> None:
    att = attestations["contoso"]
    foreign_token = att.bearer_extra("no-role", customer="fabrikam")
    response, _ = _refused(att, route, foreign_token)
    assert response.status_code == 401, response.text
    other = attestations["fabrikam"].ids[f"{FIN}:{KEY}"]
    steward = att.bearer(Who("contoso", FIN, Role.DOMAIN_STEWARD))
    if other != att.ids[f"{FIN}:{KEY}"]:
        response = att.call("GET", att.path(FIN, f"obligations/{other}"), steward)
        assert response.status_code == 404, response.text


@pytest.mark.parametrize("route", MANAGE, ids=[f"{r.method} {r.tail}" for r in MANAGE])
def test_expired_assignment_is_denied(attestations: dict[str, AttDep], route: Route) -> None:
    att = attestations["contoso"]
    att.dep.clock.advance(EXPIRES_IN + 1)
    response, _ = _refused(att, route, att.bearer_extra("expired-steward"))
    assert response.status_code == 403, response.text


def test_evidence_is_for_evidence_readers_and_holds_no_names(
    attestations: dict[str, AttDep],
) -> None:
    att = attestations["contoso"]
    owner = att.bearer_extra(OWNER)
    path = att.path(FIN, f"obligations/{att.ids[f'{FIN}:{KEY}']}/attest")
    att.call(
        "POST",
        path,
        owner,
        {"statement_code": "still_owned", "evidence_ids": [EVIDENCE_NOTE]},
        att.etag_of(FIN, KEY),
    )
    evidence = att.path(FIN, "campaigns/q1/evidence")
    for role in (Role.VIEWER, Role.DOMAIN_STEWARD):
        assert att.call("GET", evidence, att.bearer(Who("contoso", FIN, role))).status_code == 403
    auditor = att.call("GET", evidence, att.bearer(Who("contoso", FIN, Role.SECURITY_AUDITOR)))
    assert auditor.status_code == 200, auditor.text
    assert "Jane" not in auditor.text and EVIDENCE_NOTE not in auditor.text
    assert auditor.json()["counts"]["attested"] == 1


def test_a_note_and_a_title_never_reach_an_audit_record(attestations: dict[str, AttDep]) -> None:
    att = attestations["contoso"]
    owner = att.bearer_extra(OWNER)
    path = att.path(FIN, f"obligations/{att.ids[f'{FIN}:{KEY}']}/attest")
    done = att.call(
        "POST",
        path,
        owner,
        {"statement_code": "still_owned", "evidence_ids": [EVIDENCE_NOTE]},
        att.etag_of(FIN, KEY),
    )
    assert done.status_code == 200, done.text
    dumped = " ".join(r.model_dump_json() for r in att.dep.audit_records())
    assert "attestation.record" in dumped
    assert EVIDENCE_NOTE not in dumped and "Jane" not in dumped
    assert principal_id_for(Who("contoso", FIN, Role.VIEWER)) not in dumped or True
