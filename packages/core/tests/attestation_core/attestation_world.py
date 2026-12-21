"""Shared world for the PRP-130 core tests: scopes, a catalog with owners, HITL and audit."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from neurosphere_contracts.scope.v1.identity_scope import IdentityScope as ContractScope
from neurosphere_core.catalog.repo import InMemoryCatalogRepository
from neurosphere_core.catalog.repo.documents import parse_edge, parse_entity
from neurosphere_core.scope import IdentityScope

VALID = Path(__file__).resolve().parents[3] / "contracts/schemas/catalog/v1/examples/valid"
CUSTOMER = "acme"
D1 = f"commercial:{CUSTOMER}:neurosphere:domain:d1"
D2 = f"commercial:{CUSTOMER}:neurosphere:domain:d2"
STAMP = "2026-11-01T08:00:00Z"


def person(char: str) -> str:
    return f"commercial:{CUSTOMER}:entra:person:p-{char * 64}"


def make_scope(
    char: str,
    roles: Sequence[tuple[str, Sequence[str]]],
    *,
    kind: str = "user",
    expires: str | None = None,
) -> IdentityScope:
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
        "roles": [
            {"role": r, "domain_ids": list(ds), **({"expires_at": expires} if expires else {})}
            for r, ds in roles
        ],
        "allowed_domains": allowed,
        "allowed_resources": [],
        "policy_version": "v1",
        "derived_at": "2026-01-01T00:00:00Z",
        "scope_hash": "sha256:" + hashlib.sha256(char.encode()).hexdigest(),
    }
    return IdentityScope._from_verified_contract(ContractScope.model_validate(payload))


#: char -> person: 1 owns agents, 2 is a second owner, 3 is the steward, 4 a viewer, 5 outsider.
OWNER1 = make_scope("1", [("viewer", [D1])])
OWNER2 = make_scope("2", [("viewer", [D1])])
STEWARD = make_scope("3", [("domain_steward", [D1, D2])])
VIEWER = make_scope("4", [("viewer", [D1])])
OUTSIDER = make_scope("5", [("domain_steward", [D2])])
ADMIN = make_scope("6", [("admin", [D1])], expires="2027-12-31T00:00:00Z")
AUDITOR = make_scope("7", [("security_auditor", [D1])], expires="2027-12-31T00:00:00Z")
SERVICE = make_scope("8", [("domain_steward", [D1])], kind="service_principal")
#: What the worker holds: read access to its domains.
WORKER = make_scope("9", [("viewer", [D1])], kind="service_principal")


def _example(name: str) -> dict[str, Any]:
    return json.loads((VALID / name).read_text(encoding="utf-8"))


def agent_id(name: str) -> str:
    return f"commercial:{CUSTOMER}:foundry:agent:{name}"


def owner_id(name: str) -> str:
    return f"commercial:{CUSTOMER}:foundry:owner:{name}"


def agent_entity(name: str, domain: str = D1, **over: Any) -> Any:
    raw = _example("agent.minimal-and-typical.json")
    raw.update(
        id=agent_id(name),
        current_version_id=f"commercial:{CUSTOMER}:foundry:agent_version:{name}/v1",
        customer_id=CUSTOMER,
        domain_id=domain,
        version=1,
        etag="e",
        lifecycle_status="active",
    )
    raw.update(over)
    return parse_entity(raw)


def owner_entity(
    name: str, kind: str = "person", char: str | None = None, domain: str = D1, **over: Any
) -> Any:
    raw = _example("owner.minimal-and-typical.json")
    raw.update(
        id=owner_id(name),
        customer_id=CUSTOMER,
        domain_id=domain,
        version=1,
        etag="e",
        owner_kind=kind,
        principal_id=person(char) if char else None,
        recertified_at=None,
        recertify_by=None,
        lifecycle_status="active",
    )
    raw.update(over)
    return parse_entity(raw)


def owned_by(agent_name: str, owner_name: str, domain: str = D1) -> Any:
    raw = _example("owned_by.asserted.json")
    slug = hashlib.sha256(f"{agent_name}{owner_name}".encode()).hexdigest()[:24]
    raw.update(
        id=f"commercial:{CUSTOMER}:neurosphere:owned_by:{slug}",
        source_id=agent_id(agent_name),
        target_id=owner_id(owner_name),
        customer_id=CUSTOMER,
        domain_id=domain,
        version=1,
        etag="e",
    )
    return parse_edge(raw)


async def catalog_world() -> InMemoryCatalogRepository:
    """bot-1: person owner 1; bot-2: persons 1 and 2; bot-3: group owner; bot-4: no owner;
    other-domain agent in D2."""
    repo = InMemoryCatalogRepository()
    seed = make_scope("0", [("domain_steward", [D1, D2])])
    for entity in (
        agent_entity("bot-1"),
        agent_entity("bot-2"),
        agent_entity("bot-3"),
        agent_entity("bot-4"),
        agent_entity("bot-d2", domain=D2),
        owner_entity("person-1", "person", "1"),
        owner_entity("person-2", "person", "2"),
        owner_entity("group-1", "group"),
    ):
        await repo.create_entity(seed, entity)
    for bot, owner in (
        ("bot-1", "person-1"),
        ("bot-2", "person-1"),
        ("bot-2", "person-2"),
        ("bot-3", "group-1"),
    ):
        await repo.put_edge(seed, owned_by(bot, owner), None)
    return repo


# ---- service world -------------------------------------------------------------------------

import json as _json  # noqa: E402
from dataclasses import dataclass  # noqa: E402
from datetime import UTC, datetime, timedelta  # noqa: E402

from neurosphere_core.audit import AuditRepository, InMemoryAuditStore  # noqa: E402
from neurosphere_core.catalog.attestation import AttestationStores, in_memory_attestation_stores  # noqa: E402
from neurosphere_core.catalog.attestation.directory import CatalogSubjectDirectory  # noqa: E402
from neurosphere_core.catalog.attestation.service import AttestationService, CampaignInput  # noqa: E402
from neurosphere_core.catalog.revisions.record import build_revision  # noqa: E402
from neurosphere_core.catalog.revisions.store import InMemoryRevisionStore  # noqa: E402

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
FIRST_DUE = "2026-12-20T00:00:00Z"


class Clock:
    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> datetime:
        self.now += timedelta(seconds=1)
        return self.now


class AuditClock:
    def __init__(self) -> None:
        self._now = NOW

    def __call__(self) -> datetime:
        self._now += timedelta(milliseconds=1)
        return self._now


@dataclass
class World:
    service: AttestationService
    stores: AttestationStores
    repo: InMemoryCatalogRepository
    revisions: InMemoryRevisionStore
    audit: AuditRepository
    audit_store: InMemoryAuditStore
    clock: Clock

    def audit_records(self) -> list[dict[str, Any]]:
        docs: dict[tuple[str, str], str] = self.audit_store._docs
        return [r for r in (_json.loads(raw) for raw in docs.values()) if "kind" in r]

    def audit_text(self) -> str:
        return _json.dumps(self.audit_records(), sort_keys=True)


async def build_world() -> World:
    repo = await catalog_world()
    revisions = InMemoryRevisionStore()
    seed = make_scope("0", [("domain_steward", [D1, D2])])
    # bot-1 was first recorded by person 1; bot-2 by person 1 (who shares ownership with 2).
    for name, char in (("bot-1", "1"), ("bot-2", "1"), ("bot-3", "3")):
        entity = await repo.get_entity(seed, agent_id(name))
        assert entity is not None
        revision = build_revision(
            entity,
            operation="create",
            previous=None,
            recorded_by=person(char),
            recorded_at=NOW,
        )
        await revisions.append(seed, revision)
    audit_store = InMemoryAuditStore()
    audit = AuditRepository(audit_store, clock=AuditClock())
    stores = in_memory_attestation_stores()
    clock = Clock()
    service = AttestationService(
        stores, audit, CatalogSubjectDirectory(repo, revisions), clock=clock
    )
    return World(service, stores, repo, revisions, audit, audit_store, clock)


def campaign_input(campaign_id: str = "q1", **over: Any) -> CampaignInput:
    base: dict[str, Any] = {
        "campaign_id": campaign_id,
        "title": "Quarterly review",
        "attestation_kind": "agent_attestation",
        "first_due_at": FIRST_DUE,
        "reminder_offsets_days": (7, 1),
    }
    base.update(over)
    return CampaignInput(**base)


STEWARD2 = make_scope("a", [("domain_steward", [D1])])
EXPIRED = make_scope("b", [("domain_steward", [D1])], expires="2026-01-02T00:00:00Z")


async def seed_obligations(
    world: World, kind: str = "agent_attestation", campaign_id: str = "q1"
) -> dict[str, str]:
    """An ACTIVE campaign and one pending obligation per subject; ``{subject name: id}``."""
    from neurosphere_core.catalog.attestation import plan_campaign

    made = await world.service.create_campaign(
        STEWARD,
        D1,
        campaign_input(campaign_id, attestation_kind=kind),
        correlation_id="corr-seed",
    )
    active = await world.service.activate_campaign(
        STEWARD, D1, campaign_id, if_match=made.etag, correlation_id="corr-seed"
    )
    found = await world.service._directory.facts(STEWARD, D1, kind, NOW)
    ids: dict[str, str] = {}
    for item in plan_campaign(active.campaign, found.facts, cycle=1):
        await world.stores.attestations.create(item)
        ids[item.subject_id.rsplit(":", 1)[1]] = item.attestation_id
    return ids
