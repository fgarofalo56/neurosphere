"""Harness for the PRP-121 lineage export route tests. Offline.

The real authz stack and router table (``create_app``), the real ``ActionService`` and
``HitlService`` over in-memory stores as the action plane, and an in-memory catalog with agents,
grounding sources and ``reads``/``writes`` edges in FINANCE and OPERATIONS. The write-target
registry holds the Unity lineage connector over a fake store only when asked.

People (customer ``contoso``):

* STEWARD  -- domain steward on FINANCE: ``data.read`` and ``action.propose``
* VIEWER   -- viewer on FINANCE: ``data.read`` only
* OUTSIDER -- domain steward on OPERATIONS only
* EXPIRED  -- domain steward on FINANCE whose assignment expired
* NOBODY   -- no role
"""

from __future__ import annotations

import asyncio
import itertools
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Final

import authz.authz_helpers as helpers  # pyright: ignore[reportMissingImports]
import httpx
from neurosphere_api.actions import configure_action_plane
from neurosphere_api.hitl import RecheckerReviewerAuthorizer
from neurosphere_connector.write import WriteTargetRegistry
from neurosphere_contracts.catalog.v1.agent import Agent
from neurosphere_contracts.catalog.v1.grounding_source import GroundingSource
from neurosphere_contracts.catalog.v1.reads import ReadsRelation
from neurosphere_contracts.catalog.v1.writes import WritesRelation
from neurosphere_core.actions import (
    ActionService,
    GrantTablePermissionRechecker,
    InMemoryExecutionControl,
    InMemoryIntentStore,
    RecordingActionAuditor,
)
from neurosphere_core.audit import AuditRepository, InMemoryAuditStore
from neurosphere_core.auth.scope import Role
from neurosphere_core.catalog.lineage_export import ObjectRef
from neurosphere_core.catalog.repo import InMemoryCatalogRepository
from neurosphere_core.hitl import (
    DecisionLog,
    HitlService,
    InMemoryDecisionStore,
    InMemoryHitlStore,
    ReviewPolicyRegistry,
)
from neurosphere_core.scope import IdentityScope

STEWARD: Final = helpers.ALICE
VIEWER: Final = helpers.BOB
OUTSIDER: Final = helpers.CAROL
NOBODY: Final = helpers.NOBODY
EXPIRED: Final = "a05b6c7d-8e9f-4a01-b2c3-d4e5f6a7b8c9"
FINANCE: Final[str] = helpers.FINANCE
OPERATIONS: Final[str] = helpers.OPERATIONS
CUSTOMER: Final[str] = helpers.CUSTOMER
PREFIX: Final = "/api/v1/catalog/lineage-export"
ALIAS: Final = "/catalog/lineage-export"
NS: Final = "commercial:contoso"
KEY: Final = "idem-lineage-push-0001"
_EXAMPLES: Final = "packages/contracts/schemas/catalog/v1/examples"


def _ids(prefix: str) -> Callable[[], str]:
    counter = itertools.count(1)
    return lambda: f"{prefix}-{next(counter):012d}"


def _example(name: str) -> dict[str, Any]:
    import json
    from pathlib import Path

    root = Path(__file__).resolve().parents[4] / _EXAMPLES
    path = root / name
    if not path.exists():
        path = root / "valid" / name
    return json.loads(path.read_text(encoding="utf-8"))


def agent(name: str, domain: str) -> Agent:
    raw = _example("agent.minimal-and-typical.json")
    raw.update(
        id=f"{NS}:foundry:agent:{name}",
        customer_id=CUSTOMER,
        domain_id=domain,
        current_version_id=None,
        external_agent_id=None,
        version=1,
        etag="caller-etag",
        display_name=f"Agent {name}",
    )
    return Agent.model_validate(raw)


def source(name: str, domain: str, ref: str) -> GroundingSource:
    raw = _example("grounding_source.minimal-and-typical.json")
    raw.update(
        id=f"{NS}:foundry:grounding_source:{name}",
        customer_id=CUSTOMER,
        domain_id=domain,
        version=1,
        etag="caller-etag",
        display_name=name,
        resource_ref=ref,
    )
    return GroundingSource.model_validate(raw)


def edge(name: str, relation: str, who: str, what: str, domain: str, status: str) -> Any:
    raw = _example(f"{relation}.inferred.json")
    raw.update(
        id=f"{NS}:neurosphere:{relation}:{name}",
        source_id=f"{NS}:foundry:agent:{who}",
        target_id=f"{NS}:foundry:grounding_source:{what}",
        customer_id=CUSTOMER,
        domain_id=domain,
        version=1,
        etag="caller-etag",
        status=status,
    )
    model = ReadsRelation if relation == "reads" else WritesRelation
    return model.model_validate(raw)


def _seed_scope() -> IdentityScope:
    from neurosphere_contracts.scope.v1.identity_scope import IdentityScope as ContractScope

    payload: dict[str, Any] = {
        "schema_version": "1.0.0",
        "cloud": "commercial",
        "customer_id": CUSTOMER,
        "principal": {
            "principal_id": f"{NS}:idp:person:p1",
            "principal_pseudonym": "p-0001",
            "principal_kind": "user",
        },
        "roles": [{"role": "viewer", "domain_ids": [FINANCE, OPERATIONS]}],
        "allowed_domains": [FINANCE, OPERATIONS],
        "allowed_resources": [],
        "policy_version": "v1",
        "derived_at": "2026-01-01T00:00:00Z",
        "scope_hash": "sha256:" + "e" * 64,
    }
    return IdentityScope._from_verified_contract(  # pyright: ignore[reportPrivateUsage]
        ContractScope.model_validate(payload)
    )


async def seed_catalog(repo: InMemoryCatalogRepository) -> None:
    scope = _seed_scope()
    for name, domain in (("fin-bot", FINANCE), ("ops-bot", OPERATIONS)):
        await repo.create_entity(scope, agent(name, domain))
    for name, domain, ref in (
        ("orders", FINANCE, "main.sales.orders"),
        ("summary", FINANCE, "main.sales.summary"),
        ("guess", FINANCE, "main.sales.guess"),
        ("ops-table", OPERATIONS, "main.ops.secret_table"),
    ):
        await repo.create_entity(scope, source(name, domain, ref))
    for e in (
        edge("r-orders", "reads", "fin-bot", "orders", FINANCE, "asserted"),
        edge("w-summary", "writes", "fin-bot", "summary", FINANCE, "asserted"),
        edge("r-guess", "reads", "fin-bot", "guess", FINANCE, "inferred"),
        edge("r-ops", "reads", "ops-bot", "ops-table", OPERATIONS, "asserted"),
    ):
        await repo.put_edge(scope, e, None)


@dataclass
class FakeUnityLineage:
    objects: set[str] = field(default_factory=set)
    relationships: set[tuple[ObjectRef, ObjectRef]] = field(default_factory=set)
    calls: list[str] = field(default_factory=list)

    async def create_external_metadata(self, name: str, **_: str) -> None:
        self.calls.append(f"create_object:{name}")
        self.objects.add(name)

    async def external_metadata_exists(self, name: str) -> bool:
        self.calls.append(f"get_object:{name}")
        return name in self.objects

    async def delete_external_metadata(self, name: str) -> None:
        self.calls.append(f"delete_object:{name}")
        self.objects.discard(name)

    async def create_relationship(self, source: ObjectRef, target: ObjectRef) -> None:
        self.calls.append(f"create_rel:{source.name}")
        self.relationships.add((source, target))

    async def list_relationships(
        self, obj: ObjectRef, direction: str
    ) -> Sequence[tuple[ObjectRef, ObjectRef]]:
        return []

    async def delete_relationship(self, source: ObjectRef, target: ObjectRef) -> None:
        self.calls.append(f"delete_rel:{source.name}")

    @property
    def writes(self) -> list[str]:
        return [c for c in self.calls if c.startswith(("create", "delete"))]


@dataclass
class Env:
    h: Any
    repo: InMemoryCatalogRepository
    intents: InMemoryIntentStore
    audit: AuditRepository
    audit_store: InMemoryAuditStore
    registry: WriteTargetRegistry
    unity: FakeUnityLineage | None

    def call(self, method: str, who: str | None, path: str, **kw: Any) -> httpx.Response:
        headers = self.h.auth(who) if who else {}
        return self.h.client.request(method, path, headers=headers, **kw)

    def preview(
        self, who: str | None, domain: str = FINANCE, prefix: str = PREFIX, **params: Any
    ) -> httpx.Response:
        query = {"target_system": "unity_catalog", **params}
        return self.call("GET", who, f"{prefix}/domains/{domain}/preview", params=query)

    def draft(
        self, who: str | None, domain: str = FINANCE, prefix: str = PREFIX, **body: Any
    ) -> httpx.Response:
        payload = {"target_system": "unity_catalog", "idempotency_key": KEY, **body}
        return self.call("POST", who, f"{prefix}/domains/{domain}/drafts", json=payload)

    def audit_text(self) -> str:
        """Every audit document the API wrote, as one JSON text."""
        import json

        store = self.audit_store
        docs: list[dict[str, Any]] = []
        for chain in sorted({chain for (chain, _doc) in store._docs}):  # pyright: ignore[reportPrivateUsage]
            docs.extend(store.raw_documents(chain))
        return json.dumps(docs, sort_keys=True)


def make_env(*, connector: bool = False) -> Env:
    h = helpers.harness(
        helpers.policy(STEWARD, helpers.role(Role.DOMAIN_STEWARD, FINANCE)),
        helpers.policy(VIEWER, helpers.role(Role.VIEWER, FINANCE)),
        helpers.policy(OUTSIDER, helpers.role(Role.DOMAIN_STEWARD, OPERATIONS)),
        helpers.policy(EXPIRED, helpers.role(Role.DOMAIN_STEWARD, FINANCE, expires_in=-60)),
        routers={},
    )

    def clock() -> datetime:
        return datetime.fromtimestamp(h.clock(), UTC)

    audit_store = InMemoryAuditStore()
    audit = AuditRepository(audit_store, id_factory=_ids("33333333-3333-4333-8333"))
    rechecker = GrantTablePermissionRechecker()
    rechecker.grant(helpers.principal_id_for(STEWARD), CUSTOMER, FINANCE, "action.propose")
    intents = InMemoryIntentStore()
    control = InMemoryExecutionControl()
    actions = ActionService(
        intents,
        auditor=RecordingActionAuditor(),
        rechecker=rechecker,
        execution_control=control,
        clock=clock,
        id_factory=_ids("00000000-0000-4000-8000"),
    )
    policies = ReviewPolicyRegistry()
    hitl = HitlService(
        InMemoryHitlStore(),
        DecisionLog(audit, InMemoryDecisionStore()),
        audit,
        policies,
        RecheckerReviewerAuthorizer(rechecker),
        id_factory=_ids("22222222-2222-4222-8222"),
    )
    registry = WriteTargetRegistry()
    unity: FakeUnityLineage | None = None
    if connector:
        from neurosphere_connector_unity_catalog.lineage_push import UnityLineagePushConnector

        unity = FakeUnityLineage()
        registry.register(UnityLineagePushConnector(unity))
    configure_action_plane(
        h.app,
        action_service=actions,
        intent_store=intents,
        hitl_service=hitl,
        review_policies=policies,
        write_targets=registry,
        permission_rechecker=rechecker,
        execution_control=control,
        audit_repository=audit,
        clock=clock,
    )
    repo = InMemoryCatalogRepository()
    asyncio.run(seed_catalog(repo))
    h.app.state.catalog_repository = repo
    h.app.state.catalog_clock = clock
    h.app.state.audit_repository = audit
    return Env(
        h=h,
        repo=repo,
        intents=intents,
        audit=audit,
        audit_store=audit_store,
        registry=registry,
        unity=unity,
    )
