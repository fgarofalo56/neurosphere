"""Shared world of the PRP-114 decision API tests (synthetic data only, no I/O).

Customer ``acme`` (commercial). Domains: SUPPORT (the asking agent's), FINANCE (another).
Producer ``prod-support`` holds source ``src-support`` only. Catalog:

* ``AGENT``: in SUPPORT, source ``src-support`` (the producer may ask about it);
* ``FOREIGN_SOURCE_AGENT``: in SUPPORT, source ``src-other`` (not held);
* ``FINANCE_AGENT``: in FINANCE, source ``src-other`` (not held);
* ``RETIRED_AGENT``: in SUPPORT, source ``src-support``, retired;
* ``TOOL`` and ``ASSET`` in SUPPORT; ``FINANCE_TOOL`` and ``FINANCE_ASSET`` in FINANCE.

Policies are real PRP-99 documents read by a REAL :class:`PolicyDecider` through tiny in-memory
readers: ``support-models`` (SUPPORT, ``model_allow_list`` allowing ``gpt-4o``) and
``finance-models`` (FINANCE, allowing nothing but ``gpt-4o-mini``), each with an ``sdk`` binding
whose mode a test sets.
"""

from __future__ import annotations

import copy
import itertools
import json
import secrets
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

from fastapi.testclient import TestClient
from neurosphere_api.app import create_app
from neurosphere_api.governance.decide.alerts import FailOpenAlerts
from neurosphere_api.governance.decide.limits import DecideRateLimiter, EnforcementSettings
from neurosphere_api.governance.decide.locate import CatalogAgentLocator
from neurosphere_api.governance.decide.models import DecideCounters
from neurosphere_api.governance.decide.router import configure_decide
from neurosphere_api.governance.decide.scope import lookup_scope
from neurosphere_api.governance.decide.service import DecideService
from neurosphere_api.ingest import (
    IngestSettings,
    InMemoryPublisher,
    StaticProducerRegistry,
    build_service,
    configure_ingest,
)
from neurosphere_api.ingest.auth import ProducerRegistration, hash_secret
from neurosphere_contracts.audit.v1.audit_record import AuditRecord
from neurosphere_contracts.catalog.v1.agent import Agent
from neurosphere_contracts.catalog.v1.grounding_source import GroundingSource
from neurosphere_contracts.catalog.v1.tool import Tool
from neurosphere_contracts.policy.v1.policy_decision_request import PolicyDecisionRequest
from neurosphere_core.audit import AuditRepository, InMemoryAuditStore
from neurosphere_core.auth.scope.permissions import customer_control_domain_id
from neurosphere_core.catalog.repo.memory import InMemoryCatalogRepository
from neurosphere_core.cloud import Settings
from neurosphere_core.cloud.profile import CloudName
from neurosphere_core.governance.policy import (
    PolicyDecider,
    StoredBinding,
    StoredException,
    StoredPolicy,
    governance_policy_chain_id,
)
from neurosphere_core.governance.policy.models import EnforcementBinding, PolicyDefinition
from neurosphere_core.governance.policy.store import ExceptionFilters
from neurosphere_core.notifications.models import NotificationEvent
from neurosphere_core.paging import Page, PageRequest

__all__ = [
    "AGENT",
    "ASSET",
    "CONTROL",
    "CUSTOMER",
    "FINANCE",
    "FINANCE_AGENT",
    "FINANCE_ASSET",
    "FINANCE_TOOL",
    "FOREIGN_SOURCE_AGENT",
    "PRODUCER",
    "RETIRED_AGENT",
    "SOURCE",
    "SUPPORT",
    "TOOL",
    "DecideWorld",
    "Edge",
    "Publisher",
    "body",
    "build_world",
    "decision_request",
    "edge",
    "producer",
]

CUSTOMER: Final = "acme"
SUPPORT: Final = "commercial:acme:neurosphere:domain:support"
FINANCE: Final = "commercial:acme:neurosphere:domain:finance"
CONTROL: Final = customer_control_domain_id("commercial", CUSTOMER)
PRODUCER: Final = "prod-support"
SOURCE: Final = "src-support"
OTHER_SOURCE: Final = "src-other"
AGENT: Final = "commercial:acme:src-support:agent:support-bot"
FOREIGN_SOURCE_AGENT: Final = "commercial:acme:src-other:agent:twin-bot"
FINANCE_AGENT: Final = "commercial:acme:src-other:agent:ledger-bot"
RETIRED_AGENT: Final = "commercial:acme:src-support:agent:old-bot"
TOOL: Final = "commercial:acme:mcp-crm:tool:server=crm/tool=lookup"
FINANCE_TOOL: Final = "commercial:acme:mcp-crm:tool:server=ledger/tool=post"
ASSET: Final = "commercial:acme:neurosphere:grounding_source:support-kb"
FINANCE_ASSET: Final = "commercial:acme:neurosphere:grounding_source:ledger"

_EXAMPLES: Final = Path(__file__).resolve().parents[4] / "packages" / "contracts" / "schemas"
_NOW: Final = datetime(2027, 1, 15, 9, 0, tzinfo=UTC)


def _example(*parts: str) -> dict[str, Any]:
    path = _EXAMPLES.joinpath(*parts)
    return json.loads(path.read_text(encoding="utf-8"))


def producer(secret: str | None = None, **over: Any) -> ProducerRegistration:
    fields: dict[str, Any] = {
        "producer_id": PRODUCER,
        "secret_sha256": hash_secret(secret or secrets.token_urlsafe(16)),
        "customer_id": CUSTOMER,
        "cloud": "commercial",
        "sources": {SOURCE: "application"},
    }
    fields.update(over)
    return ProducerRegistration(**fields)


def decision_request(**fields: Any) -> PolicyDecisionRequest:
    body: dict[str, Any] = {
        "schema_version": "1.2.0",
        "decision_point": "sdk",
        "operation": "model_call",
        "agent_id": AGENT,
        "model": {"model_name": "gpt-5", "model_version": None, "deployment_id": None},
    }
    body.update(copy.deepcopy(fields))
    return PolicyDecisionRequest.model_validate(body)


def _agent(agent_id: str, domain: str, source: str, *, lifecycle: str = "active") -> Agent:
    body = _example("catalog", "v1", "examples", "valid", "agent.minimal-and-typical.json")
    body.update(
        id=agent_id,
        customer_id=CUSTOMER,
        domain_id=domain,
        source_id=source,
        lifecycle_status=lifecycle,
        display_name="Synthetic agent",
        current_version_id=None,
    )
    return Agent.model_validate(body)


def _tool(tool_id: str, domain: str) -> Tool:
    body = _example("catalog", "v1", "examples", "valid", "tool.minimal-and-typical.json")
    body.update(id=tool_id, customer_id=CUSTOMER, domain_id=domain)
    return Tool.model_validate(body)


def _asset(asset_id: str, domain: str) -> GroundingSource:
    body = _example(
        "catalog", "v1", "examples", "valid", "grounding_source.minimal-and-typical.json"
    )
    body.update(id=asset_id, customer_id=CUSTOMER, domain_id=domain)
    return GroundingSource.model_validate(body)


def _policy(policy_id: str, domain: str, allowed: str) -> StoredPolicy:
    body = _example("policy", "v1", "examples", "valid", "policy-definition.all-kinds.json")
    body["rules"] = [r for r in body["rules"] if r["kind"] == "model_allow_list"]
    body["rules"][0]["rule_id"] = policy_id + "-rule"
    body["rules"][0]["params"] = {
        "allowed_models": [{"model_name": allowed, "model_version": None}],
        "allowed_deployment_ids": [],
    }
    body.update(policy_id=policy_id, customer_id=CUSTOMER, domain_id=domain)
    return StoredPolicy(policy=PolicyDefinition.model_validate(body), etag='"p"')


def _binding(policy_id: str, domain: str, mode: str) -> StoredBinding:
    body = _example("policy", "v1", "examples", "valid", "enforcement-binding.gateway.json")
    body.update(
        binding_id=policy_id + "-sdk",
        customer_id=CUSTOMER,
        domain_id=domain,
        policy_id=policy_id,
        point="sdk",
        mode=mode,
    )
    return StoredBinding(binding=EnforcementBinding.model_validate(body), etag='"b"', version=1)


@dataclass
class _Policies:
    items: list[StoredPolicy]

    async def list_published(
        self, customer_id: str, domain_ids: Sequence[str] | None = None, *, limit: int = 1000
    ) -> list[StoredPolicy]:
        return [p for p in self.items if p.policy.customer_id.root == customer_id]


@dataclass
class _Bindings:
    items: list[StoredBinding]

    async def list(self, customer_id: str) -> list[StoredBinding]:
        return [b for b in self.items if b.binding.customer_id.root == customer_id]


class _Exceptions:
    async def list(
        self, customer_id: str, filters: ExceptionFilters, page: PageRequest
    ) -> Page[StoredException]:
        return Page(items=(), next_cursor=None)


@dataclass
class _Domains:
    ids: tuple[str, ...] = (SUPPORT, FINANCE, CONTROL)
    calls: int = 0

    async def domains(self, customer_id: str) -> Sequence[str]:
        self.calls += 1
        return self.ids if customer_id == CUSTOMER else ()


@dataclass
class Publisher:
    events: list[NotificationEvent] = field(default_factory=list[NotificationEvent])
    fail: bool = False

    async def publish(self, event: NotificationEvent) -> object:
        if self.fail:
            raise RuntimeError("outbox down")
        self.events.append(event)
        return []


@dataclass
class DecideWorld:
    service: DecideService
    decider: PolicyDecider
    catalog: InMemoryCatalogRepository
    audit_store: InMemoryAuditStore
    audit: AuditRepository
    bindings: _Bindings
    domains: _Domains
    publisher: Publisher
    counters: DecideCounters
    clock_now: list[float]

    def set_mode(self, mode: str, *, policy_id: str = "support-models") -> None:
        domain = SUPPORT if policy_id == "support-models" else FINANCE
        self.bindings.items = [
            b for b in self.bindings.items if b.binding.policy_id.root != policy_id
        ] + [_binding(policy_id, domain, mode)]
        self.decider.invalidate()

    async def records(self) -> list[AuditRecord]:
        return await self.audit.read_range(governance_policy_chain_id(CUSTOMER), start=0, limit=500)


async def build_world(*, rate_per_minute: int = 600, publisher: bool = True) -> DecideWorld:
    catalog = InMemoryCatalogRepository()
    seed_scope = lookup_scope("commercial", CUSTOMER, (SUPPORT, FINANCE, CONTROL))
    for entity in (
        _agent(AGENT, SUPPORT, SOURCE),
        _agent(FOREIGN_SOURCE_AGENT, SUPPORT, OTHER_SOURCE),
        _agent(FINANCE_AGENT, FINANCE, OTHER_SOURCE),
        _agent(RETIRED_AGENT, SUPPORT, SOURCE, lifecycle="retired"),
        _tool(TOOL, SUPPORT),
        _tool(FINANCE_TOOL, FINANCE),
        _asset(ASSET, SUPPORT),
        _asset(FINANCE_ASSET, FINANCE),
    ):
        await catalog.create_entity(seed_scope, entity)
    policies = _Policies(
        [
            _policy("support-models", SUPPORT, "gpt-4o"),
            _policy("finance-models", FINANCE, "gpt-4o-mini"),
        ]
    )
    bindings = _Bindings(
        [
            _binding("support-models", SUPPORT, "audit"),
            _binding("finance-models", FINANCE, "enforce"),
        ]
    )
    settings = EnforcementSettings(None)
    decider = PolicyDecider(
        policies, bindings, _Exceptions(), catalog=catalog, settings=settings, retry_seconds=0
    )
    store = InMemoryAuditStore()
    audit = AuditRepository(store)
    counters = DecideCounters()
    sink = Publisher()
    domains = _Domains()
    clock_now = [1000.0]
    ids = itertools.count(1)
    service = DecideService(
        decider=decider,
        catalog=catalog,
        locator=CatalogAgentLocator(catalog, domains),
        settings=settings,
        limiter=DecideRateLimiter(lambda: rate_per_minute, clock=lambda: clock_now[0]),
        audit=audit,
        alerts=FailOpenAlerts(counters, audit, sink if publisher else None),
        counters=counters,
        clock=lambda: _NOW,
        id_factory=lambda: f"00000000-0000-4000-8000-{next(ids):012d}",
    )
    return DecideWorld(
        service=service,
        decider=decider,
        catalog=catalog,
        audit_store=store,
        audit=audit,
        bindings=bindings,
        domains=domains,
        publisher=sink,
        counters=counters,
        clock_now=clock_now,
    )


@dataclass
class Edge:
    """The factory app with ingest configured for the given producers and this world's
    decision service; ``auth`` holds a bearer header per producer id."""

    client: TestClient
    publisher: InMemoryPublisher
    auth: dict[str, dict[str, str]]

    def post(self, body: Any, *, who: str = PRODUCER, **headers: str) -> Any:
        sent = {"Content-Type": "application/json", **self.auth.get(who, {}), **headers}
        payload = body if isinstance(body, (bytes, str)) else json.dumps(body)
        return self.client.post("/api/v1/governance/decide", content=payload, headers=sent)


def edge(
    world: DecideWorld | None,
    *registrations: tuple[str, dict[str, Any]],
    cloud: CloudName = CloudName.COMMERCIAL,
    ingest: IngestSettings | None = None,
) -> Edge:
    """``registrations``: (producer id, ProducerRegistration overrides). Default: PRODUCER."""
    wanted = registrations or ((PRODUCER, {}),)
    auth: dict[str, dict[str, str]] = {}
    regs: list[ProducerRegistration] = []
    for producer_id, over in wanted:
        secret = secrets.token_urlsafe(24)  # fake, generated per test
        regs.append(producer(secret, producer_id=producer_id, **over))
        auth[producer_id] = {"Authorization": f"Bearer {producer_id}.{secret}"}
    settings = Settings(env="local", cloud=cloud)
    publisher = InMemoryPublisher()
    service = build_service(
        settings, ingest or IngestSettings(), publisher, registry=StaticProducerRegistry(regs)
    )
    app = create_app(settings)
    configure_ingest(app, service)
    if world is not None:
        configure_decide(app, world.service)
    return Edge(client=TestClient(app), publisher=publisher, auth=auth)


def body(**fields: Any) -> dict[str, Any]:
    """A JSON request body (``decision_request`` fields, as sent on the wire)."""
    return decision_request(**fields).model_dump(mode="json")
