"""Shared world for the PRP-127 core tests: scopes, an in-memory catalog view, HITL and audit."""

from __future__ import annotations

import hashlib
import itertools
import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from neurosphere_contracts.actions.v1.actor import Actor
from neurosphere_contracts.scope.v1.identity_scope import IdentityScope as ContractScope
from neurosphere_core.audit import AuditRepository, InMemoryAuditStore
from neurosphere_core.auth.scope import Permission
from neurosphere_core.hitl import (
    DecisionLog,
    HitlService,
    InMemoryDecisionStore,
    InMemoryHitlStore,
    ReviewPolicyRegistry,
)
from neurosphere_core.risk import (
    AssessmentSectionInput,
    DeterminationInput,
    MemberInfo,
    RiskRegisterService,
    StoredSystem,
    SystemInput,
    in_memory_risk_stores,
)
from neurosphere_core.risk.store import RiskStores
from neurosphere_core.scope import IdentityScope

CUSTOMER = "acme"
NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


def dom(name: str, cloud: str = "commercial", customer: str = CUSTOMER) -> str:
    return f"{cloud}:{customer}:catalog:domain:{name}"


DOMAIN_A = dom("a")
DOMAIN_B = dom("b")
AGENT_A = "commercial:acme:foundry:agent:triage-bot"
VERSION_A = "commercial:acme:foundry:agent_version:triage-bot-v2"
DEPLOY_A = "commercial:acme:foundry:model_deployment:gpt-small"
AGENT_B = "commercial:acme:foundry:agent:payroll-bot"
AGENT_HIDDEN = "commercial:acme:foundry:agent:secret-bot"
TOOL_A = "commercial:acme:foundry:tool:search-tool"
GOV_AGENT = "government:acme:foundry:agent:triage-bot"
OTHER_CUSTOMER_AGENT = "commercial:globex:foundry:agent:triage-bot"
CONTROL = "ac-2"

#: entity id -> (entity type, domain, visible to the caller)
CATALOG: dict[str, tuple[str, str]] = {
    AGENT_A: ("agent", DOMAIN_A),
    VERSION_A: ("agent_version", DOMAIN_A),
    DEPLOY_A: ("model_deployment", DOMAIN_A),
    AGENT_B: ("agent", DOMAIN_B),
    AGENT_HIDDEN: ("agent", dom("hidden")),
    TOOL_A: ("tool", DOMAIN_A),
}


def principal_id(hex_char: str) -> str:
    return f"commercial:{CUSTOMER}:entra:person:p-{hex_char * 64}"


def make_scope(
    hex_char: str,
    roles: Sequence[tuple[str, Sequence[str]]],
    *,
    kind: str = "user",
    expires: str | None = None,
) -> IdentityScope:
    allowed = sorted({d for _, ds in roles for d in ds})
    payload: dict[str, Any] = {
        "schema_version": "1.0.0",
        "cloud": "commercial",
        "customer_id": CUSTOMER,
        "principal": {
            "principal_id": principal_id(hex_char)
            if kind == "user"
            else f"commercial:{CUSTOMER}:entra:principal:p-{hex_char * 64}",
            "principal_pseudonym": f"p-{hex_char * 64}",
            "principal_kind": kind,
        },
        "roles": [
            {
                "role": role,
                "domain_ids": list(domains),
                **({"expires_at": expires} if expires else {}),
            }
            for role, domains in roles
        ],
        "allowed_domains": allowed,
        "allowed_resources": [],
        "policy_version": "v1",
        "derived_at": "2026-01-01T00:00:00Z",
        "scope_hash": "sha256:" + hashlib.sha256(hex_char.encode()).hexdigest(),
    }
    return IdentityScope._from_verified_contract(ContractScope.model_validate(payload))


ADMIN = make_scope("a", [("admin", [DOMAIN_A])], expires="2027-01-01T00:00:00Z")
STEWARD = make_scope("b", [("domain_steward", [DOMAIN_A, DOMAIN_B])])
STEWARD_2 = make_scope("c", [("domain_steward", [DOMAIN_A])])
VIEWER = make_scope("d", [("viewer", [DOMAIN_A])])
OUTSIDER = make_scope("e", [("domain_steward", [DOMAIN_B])])
SERVICE = make_scope("f", [("domain_steward", [DOMAIN_A])], kind="service_principal")


def actor(scope: IdentityScope) -> Actor:
    contract = scope.to_contract()
    return Actor(
        principal_pseudonym=contract.principal.principal_pseudonym,
        principal_kind=contract.principal.principal_kind,
        on_behalf_of=None,
    )


class AuditClock:
    def __init__(self) -> None:
        self._now = NOW

    def __call__(self) -> datetime:
        self._now += timedelta(milliseconds=1)
        return self._now


class Clock:
    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> datetime:
        self.now += timedelta(seconds=1)
        return self.now


@dataclass
class Reviewers:
    """HITL authorizer: catalog.curate for the named principals in domain A only."""

    curators: set[str] = field(default_factory=set)

    async def can_review(
        self, principal_id: str, customer_id: str, domain_id: str, permission: Permission
    ) -> bool:
        return domain_id == DOMAIN_A and principal_id in self.curators


def _uuid_ids() -> Any:
    counter = itertools.count(1)
    return lambda: f"33333333-3333-4333-8333-{next(counter):012d}"


@dataclass
class World:
    service: RiskRegisterService
    stores: RiskStores
    hitl: HitlService
    audit: AuditRepository
    audit_store: InMemoryAuditStore
    lookups: list[tuple[str, str]]

    def audit_records(self) -> list[dict[str, Any]]:
        """Every audit record written so far (tails excluded), parsed."""
        docs: dict[tuple[str, str], str] = self.audit_store._docs
        records = [json.loads(raw) for raw in docs.values()]
        return [r for r in records if "kind" in r]

    def audit_text(self) -> str:
        return json.dumps(self.audit_records(), sort_keys=True)


def build_world(*, controls: frozenset[str] = frozenset({CONTROL, "au-2"})) -> World:
    audit_store = InMemoryAuditStore()
    audit = AuditRepository(audit_store, clock=AuditClock())
    reviewers = Reviewers({principal_id("b"), principal_id("c"), principal_id("a")})
    hitl = HitlService(
        InMemoryHitlStore(),
        DecisionLog(audit, InMemoryDecisionStore()),
        audit,
        ReviewPolicyRegistry(),
        reviewers,
        id_factory=_uuid_ids(),
    )
    lookups: list[tuple[str, str]] = []

    async def members(scope: IdentityScope, entity_id: str) -> MemberInfo | None:
        # The scope-filtered catalog: an entity in a domain the caller cannot see is None.
        lookups.append((_principal(scope), entity_id))
        found = CATALOG.get(entity_id)
        if found is None or found[1] not in scope.allowed_domains:
            return None
        return MemberInfo(entity_type=found[0], domain_id=found[1])

    stores = in_memory_risk_stores()
    service = RiskRegisterService(stores, audit, hitl, members, lambda: controls, clock=Clock())
    return World(service, stores, hitl, audit, audit_store, lookups)


def _principal(scope: IdentityScope) -> str:
    principal = scope.to_contract().principal.principal_id
    return str(getattr(principal, "root", principal))


def system_input(
    ai_system_id: str = "claims-triage", members: Sequence[str] = (AGENT_A, DEPLOY_A)
) -> SystemInput:
    return SystemInput(
        ai_system_id=ai_system_id,
        display_name="Claims triage",
        member_ids=tuple(members),
        owner_ids=(principal_id("b"),),
        intended_use="Customer-authored intended use text.",
    )


ALL_ANSWERS: tuple[dict[str, Any], ...] = tuple(
    {"question_id": q, "answer": "unknown"}
    for q in (
        "purpose-documented",
        "affects-people-decisions",
        "affects-external-people",
        "acts-without-approval",
        "human-review-of-outputs",
        "human-can-stop",
        "sensitive-data",
        "public-exposure",
    )
)


def determination(
    tier: str = "high", answers: Sequence[dict[str, Any]] = ALL_ANSWERS
) -> DeterminationInput:
    return DeterminationInput(tier=tier, answers=tuple(answers))


def sections(narrative: str = "Customer narrative.") -> list[AssessmentSectionInput]:
    return [AssessmentSectionInput("intended-use", narrative, (CONTROL,))]


async def drafted(world: World, scope: IdentityScope = STEWARD) -> StoredSystem:
    return await world.service.create_system(
        scope, DOMAIN_A, system_input(), correlation_id="corr-test"
    )
