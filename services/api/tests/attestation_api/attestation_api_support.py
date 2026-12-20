"""Harness for the PRP-130 route tests: the factory app with every registered router, the PRP-06
dev-issuer authz harness with a recording denial recorder, an in-memory audit and catalog, and
the attestation service installed on ``app.state`` exactly as the builder installs it.
Synthetic ``contoso`` ids only."""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from authz.authz_helpers import (  # pyright: ignore[reportMissingImports]
    FINANCE,
    OPERATIONS,
    Harness,
    RecordingDenials,
    harness,
    policy,
    principal_id_for,
    role,
)
from neurosphere_api.catalog.attestation import configure_attestation
from neurosphere_core.audit import AuditRepository, InMemoryAuditStore
from neurosphere_core.auth.scope import Role
from neurosphere_core.catalog.attestation import (
    AttestationStores,
    StoredObligation,
    in_memory_attestation_stores,
    plan_campaign,
)
from neurosphere_core.catalog.attestation.directory import CatalogSubjectDirectory
from neurosphere_core.catalog.attestation.service import AttestationService
from neurosphere_core.catalog.repo import InMemoryCatalogRepository
from neurosphere_core.catalog.repo.documents import parse_edge, parse_entity
from neurosphere_core.catalog.revisions.store import InMemoryRevisionStore

BASE = "/api/v1/catalog/attestations"
VALID = Path(__file__).resolve().parents[4] / "packages/contracts/schemas/catalog/v1/examples/valid"
STEWARD = "00000000-0000-4000-8000-0000000000c1"
OWNER = "00000000-0000-4000-8000-0000000000c2"
VIEWER = "00000000-0000-4000-8000-0000000000c3"
OUTSIDER = "00000000-0000-4000-8000-0000000000c4"
ADMIN = "00000000-0000-4000-8000-0000000000c5"
AUDITOR = "00000000-0000-4000-8000-0000000000c6"
EXPIRED = "00000000-0000-4000-8000-0000000000c7"
NOBODY = "00000000-0000-4000-8000-0000000000c8"
OTHER_OWNER = "00000000-0000-4000-8000-0000000000c9"
CUSTOMER = "contoso"


def agent_id(name: str) -> str:
    return f"commercial:{CUSTOMER}:foundry:agent:{name}"


def owner_id(name: str) -> str:
    return f"commercial:{CUSTOMER}:foundry:owner:{name}"


def person(object_id: str) -> str:
    return principal_id_for(object_id)


def _example(name: str) -> dict[str, Any]:
    return json.loads((VALID / name).read_text(encoding="utf-8"))


def _agent(name: str, domain: str) -> Any:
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
    return parse_entity(raw)


def _owner(name: str, kind: str, principal: str | None, domain: str) -> Any:
    raw = _example("owner.minimal-and-typical.json")
    raw.update(
        id=owner_id(name),
        customer_id=CUSTOMER,
        domain_id=domain,
        version=1,
        etag="e",
        owner_kind=kind,
        principal_id=principal,
        recertified_at=None,
        recertify_by=None,
        lifecycle_status="active",
    )
    return parse_entity(raw)


def _owned_by(agent_name: str, owner_name: str, domain: str) -> Any:
    raw = _example("owned_by.asserted.json")
    raw.update(
        id=f"commercial:{CUSTOMER}:neurosphere:owned_by:{agent_name}-{owner_name}",
        source_id=agent_id(agent_name),
        target_id=owner_id(owner_name),
        customer_id=CUSTOMER,
        domain_id=domain,
        version=1,
        etag="e",
    )
    return parse_edge(raw)


@dataclass
class AttestationWorld:
    h: Harness
    audit: AuditRepository
    stores: AttestationStores
    service: AttestationService
    denials: RecordingDenials
    catalog: InMemoryCatalogRepository
    seeded: dict[str, str] = field(default_factory=dict)

    @property
    def client(self) -> Any:
        return self.h.client

    def auth(self, who: str | None, **extra: str) -> dict[str, str]:
        headers = dict(self.h.auth(who)) if who else {}
        headers.update(extra)
        return headers

    def get(self, who: str | None, path: str, **params: Any) -> Any:
        return self.client.get(path, headers=self.auth(who), params=params or None)

    def post(self, who: str | None, path: str, body: Any = None, etag: str | None = None) -> Any:
        headers = self.auth(who, **({"If-Match": etag} if etag else {}))
        return self.client.post(path, json=body if body is not None else {}, headers=headers)

    def records(self, chain: str = "contoso.finance") -> list[Any]:
        return list(asyncio.run(self.audit.read_range(chain, start=0, limit=500)))

    def now(self) -> datetime:
        return datetime.fromtimestamp(self.h.clock.now, UTC)

    def campaign_body(self, **patch: Any) -> dict[str, Any]:
        due = datetime.fromtimestamp(self.h.clock.now + 20 * 86_400, UTC)
        body: dict[str, Any] = {
            "campaign_id": "q1",
            "title": "Quarterly agent review",
            "attestation_kind": "agent_attestation",
            "first_due_at": due.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "reminder_offsets_days": [7, 1],
        }
        body.update(patch)
        return body

    def make_active_campaign(self, campaign_id: str = "q1") -> str:
        created = self.post(
            STEWARD,
            f"{BASE}/domains/{FINANCE}/campaigns",
            self.campaign_body(campaign_id=campaign_id),
        )
        assert created.status_code == 201, created.text
        activated = self.post(
            STEWARD,
            f"{BASE}/domains/{FINANCE}/campaigns/{campaign_id}/activate",
            etag=created.headers["ETag"],
        )
        assert activated.status_code == 200, activated.text
        return campaign_id

    def seed_obligations(self, campaign_id: str = "q1") -> dict[str, str]:
        """Pending obligations for the campaign's subjects (the worker's output)."""
        stored = asyncio.run(self.stores.campaigns.get(CUSTOMER, FINANCE, campaign_id))
        assert stored is not None
        facts = asyncio.run(
            self.service._directory.facts(
                seed_scope(),
                FINANCE,
                "agent_attestation",
                self.now(),
            )
        )
        ids: dict[str, str] = {}
        for item in plan_campaign(stored.campaign, facts.facts, cycle=1):
            asyncio.run(self.stores.attestations.create(item))
            ids[item.subject_id.rsplit(":", 1)[1]] = item.attestation_id
        self.seeded.update(ids)
        return ids

    def obligation(self, attestation_id: str) -> StoredObligation:
        found = asyncio.run(self.stores.attestations.get(CUSTOMER, FINANCE, attestation_id))
        assert found is not None
        return found

    def etag(self, who: str, attestation_id: str) -> str:
        response = self.get(who, f"{BASE}/domains/{FINANCE}/obligations/{attestation_id}")
        assert response.status_code == 200, response.text
        return response.headers["ETag"]


def seed_scope() -> Any:
    """A steward of both domains: the seeding view of the catalog (never a request scope)."""
    import hashlib

    from neurosphere_contracts.scope.v1.identity_scope import IdentityScope as ContractScope
    from neurosphere_core.scope import IdentityScope

    payload: dict[str, Any] = {
        "schema_version": "1.0.0",
        "cloud": "commercial",
        "customer_id": CUSTOMER,
        "principal": {
            "principal_id": f"commercial:{CUSTOMER}:entra:person:p-{'0' * 64}",
            "principal_pseudonym": f"p-{'0' * 64}",
            "principal_kind": "user",
        },
        "roles": [{"role": "domain_steward", "domain_ids": [FINANCE, OPERATIONS]}],
        "allowed_domains": [FINANCE, OPERATIONS],
        "allowed_resources": [],
        "policy_version": "v1",
        "derived_at": "2026-01-01T00:00:00Z",
        "scope_hash": "sha256:" + hashlib.sha256(b"seed").hexdigest(),
    }
    return IdentityScope._from_verified_contract(ContractScope.model_validate(payload))


def build() -> AttestationWorld:
    denials = RecordingDenials()
    h = harness(
        policy(STEWARD, role(Role.DOMAIN_STEWARD, FINANCE)),
        policy(OWNER, role(Role.VIEWER, FINANCE)),
        policy(VIEWER, role(Role.VIEWER, FINANCE)),
        policy(OUTSIDER, role(Role.DOMAIN_STEWARD, OPERATIONS)),
        policy(ADMIN, role(Role.ADMIN, FINANCE, expires_in=86_400)),
        policy(AUDITOR, role(Role.SECURITY_AUDITOR, FINANCE, expires_in=86_400)),
        policy(EXPIRED, role(Role.DOMAIN_STEWARD, FINANCE, expires_in=1)),
        policy(NOBODY),
        policy(OTHER_OWNER, role(Role.VIEWER, FINANCE)),
        routers={},
        denials=denials,
    )
    audit = AuditRepository(InMemoryAuditStore())
    h.app.state.audit_repository = audit
    catalog = InMemoryCatalogRepository()
    stores = in_memory_attestation_stores()

    def now() -> datetime:
        return datetime.fromtimestamp(h.clock.now, UTC)

    service = AttestationService(
        stores,
        audit,
        CatalogSubjectDirectory(catalog, InMemoryRevisionStore()),
        clock=now,
    )
    configure_attestation(h.app, service, None)
    world = AttestationWorld(
        h=h, audit=audit, stores=stores, service=service, denials=denials, catalog=catalog
    )
    asyncio.run(seed_catalog(world))
    return world


async def seed_catalog(world: AttestationWorld) -> None:
    """bot-1: person OWNER; bot-2: persons OWNER and OTHER_OWNER; bot-3: a group owner."""
    for entity in (
        _agent("bot-1", FINANCE),
        _agent("bot-2", FINANCE),
        _agent("bot-3", FINANCE),
        _agent("ops-bot", OPERATIONS),
        _owner("owner-1", "person", person(OWNER), FINANCE),
        _owner("owner-2", "person", person(OTHER_OWNER), FINANCE),
        _owner("group-1", "group", None, FINANCE),
    ):
        await world.catalog.create_entity(seed_scope(), entity)
    for bot, owner in (
        ("bot-1", "owner-1"),
        ("bot-2", "owner-1"),
        ("bot-2", "owner-2"),
        ("bot-3", "group-1"),
    ):
        await world.catalog.put_edge(seed_scope(), _owned_by(bot, owner, FINANCE), None)
