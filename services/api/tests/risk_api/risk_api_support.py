"""Harness for the PRP-127 route tests: the factory app (every registered router), the PRP-06
dev-issuer authz harness, the in-memory catalog, audit and HITL, and the risk plane installed on
``app.state`` exactly as the builder installs it. Synthetic ``contoso`` ids only."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from authz.authz_helpers import (  # pyright: ignore[reportMissingImports]
    FINANCE,
    OPERATIONS,
    policy,
    principal_id_for,
    role,
)
from neurosphere_api.risk import RiskPlane, catalog_member_lookup, configure_risk_register
from neurosphere_core.auth.scope import Permission, Role
from neurosphere_core.hitl import (
    DecisionLog,
    HitlService,
    InMemoryDecisionStore,
    InMemoryHitlStore,
    ReviewPolicyRegistry,
)
from neurosphere_core.risk import RiskRegisterReader, RiskRegisterService, in_memory_risk_stores
from neurosphere_core.risk.store import RiskStores
from neurosphere_core.scope import IdentityScope
from ui_adapters_api.adapter_support import (  # pyright: ignore[reportMissingImports]
    World,
    agent_doc,
    agent_id,
    make_world,
)

BASE = "/api/v1/risk"
#: Steward of FINANCE (risk.manage, catalog.curate) - reviews assessments.
STEWARD = "00000000-0000-4000-8000-0000000000a1"
#: Admin of FINANCE (risk.manage, no catalog.curate) - drafts assessments.
ADMIN = "00000000-0000-4000-8000-0000000000a2"
#: Viewer of FINANCE (risk.read only).
VIEWER = "00000000-0000-4000-8000-0000000000a3"
#: Steward of OPERATIONS only.
OUTSIDER = "00000000-0000-4000-8000-0000000000a4"
#: Analyst of FINANCE (risk.read, no manage).
ANALYST = "00000000-0000-4000-8000-0000000000a5"
#: No role at all.
NOBODY = "00000000-0000-4000-8000-0000000000a6"
#: Steward of FINANCE whose assignment has expired.
EXPIRED = "00000000-0000-4000-8000-0000000000a7"
#: Security auditor of FINANCE (risk.read).
AUDITOR = "00000000-0000-4000-8000-0000000000a8"

FIN_AGENT = agent_id("claims-bot")
FIN_AGENT_2 = agent_id("fraud-bot")
OPS_AGENT = agent_id("ops-bot")
CONTROL = "ac-2"


def systems(domain: str = FINANCE) -> str:
    return f"{BASE}/domains/{domain}/systems"


@dataclass
class Curators:
    """HITL reviewer authorizer: catalog.curate in FINANCE for the steward only."""

    principals: frozenset[str]

    async def can_review(
        self, principal_id: str, customer_id: str, domain_id: str, permission: Permission
    ) -> bool:
        return (
            domain_id == FINANCE
            and permission == Permission.CATALOG_CURATE
            and principal_id in self.principals
        )


@dataclass
class RiskWorld:
    world: World
    service: RiskRegisterService
    hitl: HitlService
    stores: RiskStores

    @property
    def client(self) -> Any:
        return self.world.h.client

    def auth(self, who: str | None, **extra: str) -> dict[str, str]:
        headers = self.world.headers(who) if who else {}
        headers.update(extra)
        return headers

    def get(self, who: str | None, path: str, **params: Any) -> Any:
        return self.client.get(path, headers=self.auth(who), params=params or None)

    def post(self, who: str | None, path: str, body: Any = None, etag: str | None = None) -> Any:
        headers = self.auth(who, **({"If-Match": etag} if etag else {}))
        return self.client.post(path, json=body if body is not None else {}, headers=headers)

    def put(self, who: str | None, path: str, body: Any, etag: str | None = None) -> Any:
        headers = self.auth(who, **({"If-Match": etag} if etag else {}))
        return self.client.put(path, json=body, headers=headers)

    def scope(self, who: str) -> IdentityScope:
        return asyncio.run(self.world.scope_of(who))

    def records(self, chain: str = "contoso.finance") -> list[Any]:
        return self.world.records(chain)

    def create(self, who: str = STEWARD, system_id: str = "claims", **patch: Any) -> Any:
        body = {
            "ai_system_id": system_id,
            "display_name": "Claims triage",
            "member_ids": [FIN_AGENT],
            "intended_use": "Customer-authored intended use.",
        }
        body.update(patch)
        return self.post(who, systems(), body)


def answers(drop: Sequence[str] = ()) -> list[dict[str, str]]:
    ids = (
        "purpose-documented",
        "affects-people-decisions",
        "affects-external-people",
        "acts-without-approval",
        "human-review-of-outputs",
        "human-can-stop",
        "sensitive-data",
        "public-exposure",
    )
    return [{"question_id": q, "answer": "unknown"} for q in ids if q not in drop]


def build() -> RiskWorld:
    world = make_world()
    h = world.h

    for p in (
        policy(STEWARD, role(Role.DOMAIN_STEWARD, FINANCE)),
        policy(ADMIN, role(Role.ADMIN, FINANCE)),
        policy(VIEWER, role(Role.VIEWER, FINANCE)),
        policy(OUTSIDER, role(Role.DOMAIN_STEWARD, OPERATIONS)),
        policy(ANALYST, role(Role.ANALYST, FINANCE)),
        policy(NOBODY),
        policy(EXPIRED, role(Role.DOMAIN_STEWARD, FINANCE, expires_in=1)),
        policy(AUDITOR, role(Role.SECURITY_AUDITOR, FINANCE)),
    ):
        h.repo.put_principal(p)
    world.seed(
        agent_doc("claims-bot", FINANCE),
        agent_doc("fraud-bot", FINANCE),
        agent_doc("ops-bot", OPERATIONS),
    )

    def now() -> datetime:
        return datetime.fromtimestamp(h.clock.now, UTC)

    hitl = HitlService(
        InMemoryHitlStore(),
        DecisionLog(world.audit, InMemoryDecisionStore()),
        world.audit,
        ReviewPolicyRegistry(),
        Curators(frozenset({principal_id_for(STEWARD), principal_id_for(ADMIN)})),
    )
    stores = in_memory_risk_stores()
    service = RiskRegisterService(
        stores,
        world.audit,
        hitl,
        catalog_member_lookup(world.repo),
        lambda: frozenset({CONTROL, "au-2"}),
        clock=now,
    )
    configure_risk_register(h.app, RiskPlane(service, RiskRegisterReader(stores, clock=now)), None)
    return RiskWorld(world=world, service=service, hitl=hitl, stores=stores)
