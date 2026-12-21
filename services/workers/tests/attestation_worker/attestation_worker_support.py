"""Shared world of the attestation worker tests: a scripted clock, HITL, audit, a fake directory."""

from __future__ import annotations

import hashlib
import itertools
import json
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from neurosphere_contracts.actions.v1.actor import Actor
from neurosphere_contracts.scope.v1.identity_scope import IdentityScope as ContractScope
from neurosphere_core.audit import AuditRepository, InMemoryAuditStore
from neurosphere_core.auth.scope import Permission
from neurosphere_core.catalog.attestation import (
    AttestationCampaign,
    AttestationStores,
    OwnerFact,
    StoredCampaign,
    SubjectFact,
    in_memory_attestation_stores,
)
from neurosphere_core.catalog.attestation.directory import DirectoryResult
from neurosphere_core.catalog.repo import InMemoryCatalogRepository
from neurosphere_core.catalog.repo.documents import parse_entity
from neurosphere_core.hitl import (
    DecisionLog,
    HitlService,
    InMemoryDecisionStore,
    InMemoryHitlStore,
    ReviewPolicyRegistry,
)
from neurosphere_core.notifications.models import NotificationEvent
from neurosphere_core.scope import IdentityScope
from neurosphere_workers.attestation.engine import AttestationEngine
from neurosphere_workers.attestation.stamp import CatalogOwnerStamper

CUSTOMER = "acme"
D1 = f"commercial:{CUSTOMER}:neurosphere:domain:d1"
D2 = f"commercial:{CUSTOMER}:neurosphere:domain:d2"
T0 = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
FIRST_DUE = datetime(2026, 12, 20, 0, 0, tzinfo=UTC)
VALID = Path(__file__).resolve().parents[4] / "packages/contracts/schemas/catalog/v1/examples/valid"


def person(char: str) -> str:
    return f"commercial:{CUSTOMER}:entra:person:p-{char * 64}"


def make_scope(char: str, roles: list[tuple[str, list[str]]], kind: str = "user") -> IdentityScope:
    allowed = sorted({d for _, ds in roles for d in ds})
    principal = (
        person(char) if kind == "user" else f"commercial:{CUSTOMER}:entra:principal:p-{char * 64}"
    )
    payload: dict[str, Any] = {
        "schema_version": "1.0.0",
        "cloud": "commercial",
        "customer_id": CUSTOMER,
        "principal": {
            "principal_id": principal,
            "principal_pseudonym": f"p-{char * 64}",
            "principal_kind": kind,
        },
        "roles": [{"role": r, "domain_ids": ds} for r, ds in roles],
        "allowed_domains": allowed,
        "allowed_resources": [],
        "policy_version": "v1",
        "derived_at": "2026-01-01T00:00:00Z",
        "scope_hash": "sha256:" + hashlib.sha256(char.encode()).hexdigest(),
    }
    return IdentityScope._from_verified_contract(ContractScope.model_validate(payload))


WORKER = make_scope("9", [("viewer", [D1])], kind="service_principal")
CURATOR = make_scope("3", [("domain_steward", [D1])])
OWNER = make_scope("1", [("viewer", [D1])])


def actor_of(scope: IdentityScope) -> Actor:
    contract = scope.to_contract()
    return Actor(
        principal_pseudonym=contract.principal.principal_pseudonym,
        principal_kind=contract.principal.principal_kind,
        on_behalf_of=None,
    )


class Scopes:
    def __init__(self, scope: IdentityScope = WORKER) -> None:
        self.scope = scope

    async def get(self) -> IdentityScope:
        return self.scope


class Clock:
    def __init__(self, now: datetime = T0) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **kw: float) -> None:
        self.now += timedelta(**kw)


class Sink:
    """A local notification sink: records events, de-duplicating on the key like the outbox."""

    def __init__(self) -> None:
        self.events: list[NotificationEvent] = []
        self._keys: set[str] = set()
        self.published = 0

    async def publish(self, event: NotificationEvent) -> list[Any]:
        self.published += 1
        if event.dedup_key in self._keys:
            return []
        self._keys.add(event.dedup_key)
        self.events.append(event)
        return [event]

    def classes(self) -> list[str]:
        return [e.event_class for e in self.events]


class Directory:
    """A scripted catalog view: the facts the worker would read in its scope."""

    def __init__(self, facts: list[SubjectFact]) -> None:
        self.facts_list = facts

    async def facts(
        self,
        scope: IdentityScope,
        domain_id: str,
        kind: str,
        now: datetime,
        *,
        max_subjects: int = 0,
        max_seconds: float = 0,
    ) -> DirectoryResult:
        if domain_id not in scope.allowed_domains:
            return DirectoryResult((), False)
        wanted = "owner" if kind == "owner_recertification" else "agent"
        return DirectoryResult(
            tuple(
                f for f in self.facts_list if f.domain_id == domain_id and f.subject_type == wanted
            ),
            False,
        )

    async def fact(
        self, scope: IdentityScope, subject_id: str, now: datetime, *, with_maker: bool = False
    ) -> SubjectFact | None:
        return next((f for f in self.facts_list if f.subject_id == subject_id), None)


def agent_fact(name: str, *owners: OwnerFact, domain: str = D1) -> SubjectFact:
    return SubjectFact(
        subject_id=f"commercial:{CUSTOMER}:foundry:agent:{name}",
        subject_type="agent",
        domain_id=domain,
        active=True,
        tags=(),
        owners=owners,
    )


def person_owner(name: str, char: str) -> OwnerFact:
    return OwnerFact(f"commercial:{CUSTOMER}:foundry:owner:{name}", "person", person(char), True)


def group_owner(name: str) -> OwnerFact:
    return OwnerFact(f"commercial:{CUSTOMER}:foundry:owner:{name}", "group", None, True)


class Reviewers:
    async def can_review(
        self, principal_id: str, customer_id: str, domain_id: str, permission: Permission
    ) -> bool:
        return principal_id in {person("1"), person("3"), person("4")}


def _uuids() -> Any:
    counter = itertools.count(1)
    return lambda: f"44444444-4444-4444-8444-{next(counter):012d}"


@dataclass
class World:
    engine: AttestationEngine
    stores: AttestationStores
    hitl: HitlService
    sink: Sink
    clock: Clock
    audit_store: InMemoryAuditStore
    audit: AuditRepository
    directory: Directory
    catalog: InMemoryCatalogRepository
    scopes: Scopes
    extras: dict[str, Any] = field(default_factory=dict)

    def audit_text(self) -> str:
        docs: dict[tuple[str, str], str] = self.audit_store._docs
        return json.dumps([json.loads(r) for r in docs.values()], sort_keys=True)

    def engine_again(self, **kw: Any) -> AttestationEngine:
        """A second engine over the same stores (a second worker)."""
        return make_engine(self, **kw)


def make_engine(world: World, **kw: Any) -> AttestationEngine:
    options: dict[str, Any] = {
        "customer_id": CUSTOMER,
        "stamper": CatalogOwnerStamper(world.catalog),
        "hitl": world.hitl,
        "publisher": world.sink,
        "clock": world.clock,
    }
    options.update(kw)
    return AttestationEngine(world.stores, world.directory, world.scopes, world.audit, **options)


def build_world(facts: list[SubjectFact] | None = None, **engine_kw: Any) -> World:
    audit_store = InMemoryAuditStore()
    ticks = itertools.count()
    audit = AuditRepository(audit_store, clock=lambda: T0 + timedelta(milliseconds=next(ticks)))
    hitl = HitlService(
        InMemoryHitlStore(),
        DecisionLog(audit, InMemoryDecisionStore()),
        audit,
        ReviewPolicyRegistry(),
        Reviewers(),
        id_factory=_uuids(),
    )
    world = World(
        engine=None,  # type: ignore[arg-type]
        stores=in_memory_attestation_stores(),
        hitl=hitl,
        sink=Sink(),
        clock=Clock(),
        audit_store=audit_store,
        audit=audit,
        directory=Directory(
            facts
            if facts is not None
            else [
                agent_fact("bot-1", person_owner("p1", "1")),
                agent_fact("bot-2", person_owner("p1", "1"), person_owner("p2", "2")),
                agent_fact("bot-3", group_owner("g1")),
            ]
        ),
        catalog=InMemoryCatalogRepository(),
        scopes=Scopes(),
    )
    world.engine = make_engine(world, **engine_kw)
    return world


def campaign(**over: Any) -> AttestationCampaign:
    base: dict[str, Any] = {
        "campaign_id": "q1",
        "cloud": "commercial",
        "customer_id": CUSTOMER,
        "domain_id": D1,
        "title": "Quarterly review",
        "attestation_kind": "agent_attestation",
        "first_due_at": "2026-12-20T00:00:00Z",
        "reminder_offsets_days": [7, 1],
        "escalation_days": 7,
        "valid_for_days": 365,
        "status": "active",
        "created_by": person("3"),
        "created_at": "2026-12-01T00:00:00Z",
        "updated_at": "2026-12-01T00:00:00Z",
        "activated_at": "2026-12-01T00:00:00Z",
    }
    base.update(over)
    return AttestationCampaign.model_validate(base)


async def add_campaign(world: World, **over: Any) -> StoredCampaign:
    return await world.stores.campaigns.create(campaign(**over))


def owner_entity(name: str, char: str, **over: Any) -> Any:
    raw = json.loads((VALID / "owner.minimal-and-typical.json").read_text(encoding="utf-8"))
    raw.update(
        id=f"commercial:{CUSTOMER}:foundry:owner:{name}",
        customer_id=CUSTOMER,
        domain_id=D1,
        version=1,
        etag="e",
        owner_kind="person",
        principal_id=person(char),
        recertified_at=None,
        recertify_by=None,
        lifecycle_status="active",
    )
    raw.update(over)
    return parse_entity(raw)
