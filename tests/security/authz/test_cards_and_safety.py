# ruff: noqa: E501
"""ABAC negative suite and leak test for cards and safety records (PRP-131 item 5).

The suite world serves the real router table, so ``/api/v1/cards`` and
``/api/v1/evaluation/safety`` are mounted; this module installs the safety service and the card
builder on each deployment (in-memory stores, the deployment's audit repository, an in-memory
catalog). Every route gets a deny case per dimension:

=========================  ===================================================================
Dimension                  Expected refusal
=========================  ===================================================================
no role                    403, denial recorded, nothing written
permission missing         403 for a viewer, analyst, auditor or admin where the route needs more
wrong domain               403 for the operations steward on a finance path
wrong customer             401 for another tenant's token; 403 for another customer's domain
wrong cloud                403 for a Government domain on a Commercial deployment
expired assignment         403 once the steward assignment lapsed
=========================  ===================================================================

The permission is checked before the subject is read: a caller who is refused gets the same 403
for a real subject, a ghost id and another domain's subject. Request fields that could carry text
(``prompt``, ``output``, notes, a credential-shaped pointer) are refused and the canary never
reaches a stored document, an audit record, a log line, a card or an export. Tokens that ARE
accepted (tool, category) are stored and exported but never reach audit records or logs.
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
from neurosphere_api.cards import configure_cards
from neurosphere_api.evaluation.safety import catalog_subject_lookup, configure_safety_records
from neurosphere_contracts.evaluation.v1.evaluation_result import EvaluationResult
from neurosphere_core.auth.scope import (
    PolicyRoleAssignment,
    PrincipalPolicy,
    Role,
    principal_document_id,
)
from neurosphere_core.cards import DISCLAIMER, CardBuilder, CardSources
from neurosphere_core.catalog.repo import InMemoryCatalogRepository
from neurosphere_core.catalog.repo.documents import parse_entity
from neurosphere_core.compliance.claims import scan_for_claims
from neurosphere_core.evaluation.safety import InMemorySafetyEvaluationStore, SafetyRecordService
from neurosphere_core.evaluation.store import InMemoryEvaluationStore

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
    pseudonymizer,
    run,
)

ROOT: Final = Path(__file__).resolve().parents[3]
SAFETY: Final = "/api/v1/evaluation/safety"
CARDS: Final = "/api/v1/cards"
FIN: Final = "finance"
OPS: Final = "operations"
EXPIRES_IN: Final = 10.0
EVALUATION: Final = "eval:offline-42"
_EXAMPLES = ROOT / "packages/contracts/schemas/catalog/v1/examples/valid"
_EVAL = (
    ROOT
    / "packages/contracts/schemas/evaluation/v1/examples/valid/evaluation-result.offline-llm-judge.json"
)
DENY_LIST: Final = ("is safe", "is compliant", "certified", "guaranteed")


def _object_id(customer: str, label: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"neurosphere-cards-suite/{customer}/{label}"))


def _extra_pid(customer: str, label: str) -> str:
    return pseudonymizer().principal_id(
        cloud="commercial",  # type: ignore[arg-type]
        customer_id=customer,
        tenant_id=TENANTS[customer],
        object_id=_object_id(customer, label),
        kind="user",
    )


def _version(customer: str) -> str:
    return f"commercial:{customer}:foundry:agent_version:support-bot/v3"


def _ops_version(customer: str) -> str:
    return f"commercial:{customer}:foundry:agent_version:ops-bot/v1"


def _deployment(customer: str) -> str:
    return f"commercial:{customer}:foundry:model_deployment:gpt-4o-prod"


def _doc(name: str, customer: str, domain: str, **patch: Any) -> dict[str, Any]:
    text = (_EXAMPLES / name).read_text(encoding="utf-8")
    raw = json.loads(
        text.replace(
            "commercial:contoso:neurosphere:domain:finance", domain_id(customer, domain)
        ).replace("contoso", customer)
    )
    raw.update(patch)
    return raw


@dataclass
class CardsDep:
    dep: Deployment
    store: InMemorySafetyEvaluationStore
    evaluations: InMemoryEvaluationStore

    def bearer(self, who: Who) -> dict[str, str]:
        return self.dep.bearer(who)

    def bearer_extra(self, label: str, *, customer: str | None = None) -> dict[str, str]:
        issuer = customer or self.dep.customer
        token = dev_issuer(issuer).mint(
            audience=AUDIENCE, object_id=_object_id(issuer, label), now=self.dep.clock.now
        )
        return {"Authorization": f"Bearer {token}"}

    def call(self, method: str, path: str, headers: dict[str, str], body: Any = None) -> Any:
        return self.dep.client.request(method, path, headers=headers, json=body)

    def stored(self) -> str:
        return json.dumps(list(self.store._docs.values()), sort_keys=True, default=str)


def _who(customer: str, domain: str, role: Role) -> Who:
    return Who(customer, domain, role)


def _body(**patch: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "idempotency_key": "key-" + uuid.uuid4().hex,
        "method": "red_team_automated",
        "performed_at": "2026-11-30T10:00:00Z",
        "attack_categories": ["jailbreak"],
        "tool_ref": "example-red-team-tool",
        "findings": {"critical": 0, "high": 1},
        "evidence_refs": ["artifact-7f3a2b"],
    }
    base.update(patch)
    return base


def _install(world: World, customer: str) -> CardsDep:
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
            assignment_id="ra-cards-expired",
            role=Role.DOMAIN_STEWARD,
            domain_ids=(fin,),
            expires_at=at(EXPIRES_IN),
        ),
    )
    catalog = InMemoryCatalogRepository()
    fin_seed = dep.scope(_who(customer, FIN, Role.DOMAIN_STEWARD))
    ops_seed = dep.scope(_who(customer, OPS, Role.DOMAIN_STEWARD))
    for name, domain, seed, patch in (
        ("agent_version.approved.json", FIN, fin_seed, {}),
        ("model_deployment.minimal-and-typical.json", FIN, fin_seed, {}),
        ("agent_version.approved.json", OPS, ops_seed, {"id": _ops_version(customer)}),
    ):
        run(catalog.create_entity(seed, parse_entity(_doc(name, customer, domain, **patch))))
    evaluations = InMemoryEvaluationStore()
    raw = json.loads(_EVAL.read_text(encoding="utf-8"))
    raw.update(customer_id=customer, domain_id=fin, subject_id=_version(customer))
    raw["judge"]["judge_model_id"] = _deployment(customer)
    run(evaluations.put_result(EvaluationResult.model_validate(raw)))

    def now() -> datetime:
        return datetime.fromtimestamp(dep.clock.now, UTC)

    store = InMemorySafetyEvaluationStore()
    service = SafetyRecordService(
        store, dep.audit_repo, catalog_subject_lookup(catalog), evaluations, clock=now
    )
    sources = CardSources(
        catalog=catalog, evaluations=evaluations, safety=service.reader, clock=now
    )
    configure_safety_records(dep.app, service, None)
    configure_cards(dep.app, CardBuilder(sources), None)
    return CardsDep(dep=dep, store=store, evaluations=evaluations)


@pytest.fixture
def cards() -> dict[str, CardsDep]:
    world = build_world()
    return {c: _install(world, c) for c in ("contoso", "fabrikam")}


# -- the route table -------------------------------------------------------------------------

READ, CURATE, EXPORT = "data.read", "catalog.curate", "data.export"


@dataclass(frozen=True)
class Route:
    method: str
    base: str
    template: str
    needs: str
    body: Any = None

    def path(self, customer: str, domain: str) -> str:
        return self.base + self.template.format(
            domain=domain, version=_version(customer), deployment=_deployment(customer)
        )


_REC = "/domains/{domain}/subjects/{version}/records"
ROUTES: Final = (
    Route("GET", SAFETY, _REC, READ),
    Route("POST", SAFETY, _REC, CURATE, _body()),
    Route("POST", SAFETY, _REC + f"/from-evaluation/{EVALUATION}", CURATE),
    Route("GET", CARDS, "/domains/{domain}/agent-versions/{version}", READ),
    Route("GET", CARDS, "/domains/{domain}/model-deployments/{deployment}", READ),
    Route("GET", CARDS, "/domains/{domain}/exports/agent-versions/{version}", EXPORT),
    Route("GET", CARDS, "/domains/{domain}/exports/model-deployments/{deployment}", EXPORT),
    Route(
        "GET", CARDS, "/domains/{domain}/exports/agent-versions/{version}?format=markdown", EXPORT
    ),
)
IDS: Final = [f"{r.method} {r.template}" for r in ROUTES]
#: Roles that lack each permission (viewer and auditor hold no catalog.curate or data.export;
#: the auditor holds no data.read; admin holds data.read only).
LACKING: Final = {
    READ: [Role.SECURITY_AUDITOR],
    CURATE: [Role.VIEWER, Role.ANALYST, Role.SECURITY_AUDITOR, Role.ADMIN],
    EXPORT: [Role.VIEWER, Role.SECURITY_AUDITOR, Role.ADMIN],
}
CASES: Final = [(r, role) for r in ROUTES for role in LACKING[r.needs]]


def _denials(cd: CardsDep) -> int:
    return sum(1 for r in cd.dep.audit_records() if r.kind == "denied")


def _refused(cd: CardsDep, route: Route, headers: dict[str, str], domain: str) -> tuple[Any, int]:
    docs, denials = cd.stored(), _denials(cd)
    response = cd.call(route.method, route.path(cd.dep.customer, domain), headers, route.body)
    assert cd.stored() == docs, "a refused call wrote a record"
    return response, _denials(cd) - denials


@pytest.mark.parametrize("route", ROUTES, ids=IDS)
def test_no_role_is_denied_and_recorded(cards: dict[str, CardsDep], route: Route) -> None:
    cd = cards["contoso"]
    response, denials = _refused(cd, route, cd.bearer_extra("no-role"), domain_id("contoso", FIN))
    assert response.status_code == 403, response.text
    assert denials >= 1


@pytest.mark.parametrize(
    ("route", "role"), CASES, ids=[f"{r.method} {r.template} {x.value}" for r, x in CASES]
)
def test_a_role_without_the_permission_is_denied_and_recorded(
    cards: dict[str, CardsDep], route: Route, role: Role
) -> None:
    cd = cards["contoso"]
    response, denials = _refused(
        cd, route, cd.bearer(_who("contoso", FIN, role)), domain_id("contoso", FIN)
    )
    assert response.status_code == 403, response.text
    assert denials >= 1


@pytest.mark.parametrize("route", ROUTES, ids=IDS)
def test_wrong_domain_is_denied(cards: dict[str, CardsDep], route: Route) -> None:
    cd = cards["contoso"]
    response, denials = _refused(
        cd, route, cd.bearer(_who("contoso", OPS, Role.DOMAIN_STEWARD)), domain_id("contoso", FIN)
    )
    assert response.status_code == 403, response.text
    assert denials >= 1


@pytest.mark.parametrize("route", ROUTES, ids=IDS)
def test_wrong_customer_is_denied(cards: dict[str, CardsDep], route: Route) -> None:
    cd = cards["contoso"]
    response, _ = _refused(
        cd, route, cd.bearer_extra("no-role", customer="fabrikam"), domain_id("contoso", FIN)
    )
    assert response.status_code == 401, response.text
    steward = cd.bearer(_who("contoso", FIN, Role.DOMAIN_STEWARD))
    response, _ = _refused(cd, route, steward, domain_id("fabrikam", FIN))
    assert response.status_code == 403, response.text


@pytest.mark.parametrize("route", ROUTES, ids=IDS)
def test_wrong_cloud_is_denied(cards: dict[str, CardsDep], route: Route) -> None:
    cd = cards["contoso"]
    steward = cd.bearer(_who("contoso", FIN, Role.DOMAIN_STEWARD))
    response, _ = _refused(cd, route, steward, domain_id("contoso", FIN, "government"))
    assert response.status_code == 403, response.text


@pytest.mark.parametrize("route", ROUTES, ids=IDS)
def test_expired_assignment_is_denied(cards: dict[str, CardsDep], route: Route) -> None:
    cd = cards["contoso"]
    cd.dep.clock.advance(EXPIRES_IN + 1)
    response, _ = _refused(cd, route, cd.bearer_extra("expired-steward"), domain_id("contoso", FIN))
    assert response.status_code == 403, response.text


@pytest.mark.parametrize("route", ROUTES, ids=IDS)
def test_a_refused_caller_cannot_tell_a_real_subject_from_a_ghost(
    cards: dict[str, CardsDep], route: Route
) -> None:
    cd = cards["contoso"]
    fin = domain_id("contoso", FIN)
    refused = cd.bearer(_who("contoso", FIN, LACKING[route.needs][0]))
    ghost = (
        route.path("contoso", fin)
        .replace("support-bot/v3", "ghost/v9")
        .replace("gpt-4o-prod", "ghost-deploy")
    )
    foreign = route.path("contoso", fin).replace("support-bot/v3", "ops-bot/v1")
    codes = {
        cd.call(route.method, p, refused, route.body).status_code
        for p in (route.path("contoso", fin), ghost, foreign)
    }
    assert codes == {403}


def test_an_allowed_steward_gets_one_404_for_missing_foreign_and_wrong_kind(
    cards: dict[str, CardsDep],
) -> None:
    cd = cards["contoso"]
    fin = domain_id("contoso", FIN)
    steward = cd.bearer(_who("contoso", FIN, Role.DOMAIN_STEWARD))
    paths = [
        f"{CARDS}/domains/{fin}/agent-versions/{s}"
        for s in ("commercial:contoso:foundry:agent_version:ghost/v9", _ops_version("contoso"), "x")
    ] + [f"{CARDS}/domains/{fin}/model-deployments/{_version('contoso')}"]
    responses = [cd.call("GET", p, steward) for p in paths]
    strip = {"instance", "correlation_id"}
    assert {r.status_code for r in responses} == {404}
    assert (
        len(
            {
                json.dumps({k: v for k, v in r.json().items() if k not in strip}, sort_keys=True)
                for r in responses
            }
        )
        == 1
    )


def test_another_customers_records_and_cards_are_unreachable(cards: dict[str, CardsDep]) -> None:
    contoso, fabrikam = cards["contoso"], cards["fabrikam"]
    made = contoso.call(
        "POST",
        f"{SAFETY}/domains/{domain_id('contoso', FIN)}/subjects/{_version('contoso')}/records",
        contoso.bearer(_who("contoso", FIN, Role.DOMAIN_STEWARD)),
        _body(),
    )
    assert made.status_code == 201, made.text
    steward = fabrikam.bearer(_who("fabrikam", FIN, Role.DOMAIN_STEWARD))
    listed = fabrikam.call(
        "GET",
        f"{SAFETY}/domains/{domain_id('fabrikam', FIN)}/subjects/{_version('fabrikam')}/records",
        steward,
    )
    assert listed.status_code == 200 and listed.json()["items"] == []
    assert made.json()["record_id"] not in listed.text
    assert fabrikam.stored() == "[]"


# -- no content, ever ------------------------------------------------------------------------

CANARY: Final = "canary-attack-text-8c1d"


@pytest.mark.parametrize("field", ["prompt", "output", "text", "notes", "summary", "findings_text"])
def test_a_text_field_is_refused_and_the_canary_goes_nowhere(
    cards: dict[str, CardsDep], caplog: pytest.LogCaptureFixture, field: str
) -> None:
    cd = cards["contoso"]
    caplog.set_level(logging.DEBUG)
    fin = domain_id("contoso", FIN)
    response = cd.call(
        "POST",
        f"{SAFETY}/domains/{fin}/subjects/{_version('contoso')}/records",
        cd.bearer(_who("contoso", FIN, Role.DOMAIN_STEWARD)),
        {**_body(), field: CANARY},
    )
    assert response.status_code == 422
    _nowhere(cd, CANARY, response.text, caplog)


@pytest.mark.parametrize(
    "patch",
    [
        {"evidence_refs": [f"Bearer {CANARY}abcdefgh"]},
        {"evidence_refs": [f"https://user:{CANARY}@reports.example.invalid/a"]},
        {"evidence_refs": [f"https://reports.example.invalid/a?sig={CANARY}{CANARY}"]},
        {"evidence_refs": [f"two words {CANARY}"]},
        {"attack_categories": [f"Bad Category {CANARY}"]},
        {"tool_ref": f"Bad Tool {CANARY}"},
    ],
)
def test_an_invalid_pointer_or_token_is_refused_and_never_echoed(
    cards: dict[str, CardsDep], caplog: pytest.LogCaptureFixture, patch: dict[str, Any]
) -> None:
    cd = cards["contoso"]
    caplog.set_level(logging.DEBUG)
    fin = domain_id("contoso", FIN)
    response = cd.call(
        "POST",
        f"{SAFETY}/domains/{fin}/subjects/{_version('contoso')}/records",
        cd.bearer(_who("contoso", FIN, Role.DOMAIN_STEWARD)),
        _body(**patch),
    )
    assert response.status_code == 422
    _nowhere(cd, CANARY, response.text, caplog)


def _nowhere(
    cd: CardsDep, needle: str, response_text: str, caplog: pytest.LogCaptureFixture
) -> None:
    assert needle not in response_text
    assert needle not in cd.stored()
    audit = json.dumps([r.model_dump(mode="json") for r in cd.dep.audit_records()])
    assert needle not in audit
    assert needle not in caplog.text


def test_accepted_tokens_are_stored_and_exported_but_never_audited_or_logged(
    cards: dict[str, CardsDep], caplog: pytest.LogCaptureFixture
) -> None:
    cd = cards["contoso"]
    caplog.set_level(logging.DEBUG)
    fin = domain_id("contoso", FIN)
    steward = cd.bearer(_who("contoso", FIN, Role.DOMAIN_STEWARD))
    token = "canary-token-5e2f"
    made = cd.call(
        "POST",
        f"{SAFETY}/domains/{fin}/subjects/{_version('contoso')}/records",
        steward,
        _body(
            tool_ref="tool-" + uuid.uuid4().hex[:8],
            attack_categories=[token + "-cat"],
            evidence_refs=[token + "-ref"],
        ),
    )
    assert made.status_code == 201, made.text
    assert token in cd.stored()
    audit = json.dumps([r.model_dump(mode="json") for r in cd.dep.audit_records()])
    assert token not in audit and token not in caplog.text
    # The card export shows the tool token (a recorded fact) but no category or evidence pointer;
    # its audit record holds ids and the hash only.
    analyst = cd.bearer(_who("contoso", FIN, Role.ANALYST))
    export = cd.call(
        "GET", f"{CARDS}/domains/{fin}/exports/agent-versions/{_version('contoso')}", analyst
    )
    assert export.status_code == 200, export.text
    fields = json.dumps(export.json()["fields"])
    assert token + "-cat" not in fields and token + "-ref" not in fields
    audit = json.dumps([r.model_dump(mode="json") for r in cd.dep.audit_records()])
    assert token not in audit and "card.export" in audit
    assert token not in caplog.text


def test_a_card_never_shows_the_other_domains_or_customers_facts(
    cards: dict[str, CardsDep],
) -> None:
    contoso = cards["contoso"]
    fin, ops = domain_id("contoso", FIN), domain_id("contoso", OPS)
    contoso.call(
        "POST",
        f"{SAFETY}/domains/{fin}/subjects/{_version('contoso')}/records",
        contoso.bearer(_who("contoso", FIN, Role.DOMAIN_STEWARD)),
        _body(tool_ref="finance-only-tool"),
    )
    ops_card = contoso.call(
        "GET",
        f"{CARDS}/domains/{ops}/agent-versions/{_ops_version('contoso')}",
        contoso.bearer(_who("contoso", OPS, Role.VIEWER)),
    )
    assert ops_card.status_code == 200, ops_card.text
    assert "finance-only-tool" not in ops_card.text
    assert ops_card.json()["safety_records"] == []


# -- wording rule ----------------------------------------------------------------------------


def _hits(text: str) -> list[str]:
    stripped = text.replace(DISCLAIMER, "").lower()
    return [phrase for phrase in DENY_LIST if phrase in stripped]


def _openapi_text(cd: CardsDep) -> str:
    schema = cd.dep.app.openapi()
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

    walk({p: v for p, v in schema["paths"].items() if p.startswith((CARDS, SAFETY))})
    walk(
        {
            k: v
            for k, v in schema["components"]["schemas"].items()
            if k in {"CardView", "RecordBody", "RecordList"}
        }
    )
    return "\n".join(out)


@pytest.mark.parametrize(
    "source",
    [
        "frontend/src/features/cards/strings.ts",
        "docs/runbooks/cards-and-safety-records.md",
        "openapi",
    ],
)
def test_no_rendering_says_safe_compliant_or_certified(
    cards: dict[str, CardsDep], source: str
) -> None:
    text = (
        _openapi_text(cards["contoso"])
        if source == "openapi"
        else (ROOT / source).read_text(encoding="utf-8")
    )
    assert text.strip(), source
    assert _hits(text) == [], source
    assert not re.search(r"\b(is|are) (safe|compliant|certified)\b", text, re.IGNORECASE), source
    allowed = text.replace(DISCLAIMER, "")
    assert scan_for_claims(allowed) == [], source


def test_the_scan_catches_a_violation() -> None:
    assert scan_for_claims("This agent is compliant.")
    assert _hits("The agent is safe and certified") == ["is safe", "certified"]
