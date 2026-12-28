"""Harness for the PRP-133 ticket route tests. Offline.

The factory app (every registered router) behind the PRP-06 dev-issuer authz harness with a
recording denial recorder; the PRP-132 incident service; the real ``ActionService`` and
``HitlService`` over in-memory stores as the action plane; an in-memory catalog; and, when asked,
the GitHub Issues connector registered exactly as ``register_write_targets`` would, over a fake
GitHub (``httpx.MockTransport``). Synthetic ``contoso`` ids only.

People:

* STEWARD  -- domain steward on FINANCE (incident.manage, action.propose/execute/approve)
* CHECKER  -- a second domain steward on FINANCE (the approver)
* ANALYST  -- analyst on FINANCE (action.propose, no incident.manage)
* ADMIN    -- admin on FINANCE (no incident.manage, GD-24)
* VIEWER   -- viewer on FINANCE
* OUTSIDER -- domain steward on OPERATIONS only
"""

from __future__ import annotations

import asyncio
import itertools
import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

import httpx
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
from neurosphere_api.actions import configure_action_plane
from neurosphere_api.hitl import RecheckerReviewerAuthorizer
from neurosphere_api.incidents import configure_incidents
from neurosphere_connector.write import WriteTargetRegistry
from neurosphere_connector_github_issues import TicketsGithubSettings, build_ticket_targets
from neurosphere_contracts.catalog.v1.agent import Agent
from neurosphere_core.actions import (
    ActionService,
    GrantTablePermissionRechecker,
    InMemoryExecutionControl,
    InMemoryIntentStore,
    IntentKey,
    RecordingActionAuditor,
)
from neurosphere_core.actions.targets import ACTION_CONNECTORS
from neurosphere_core.audit import AuditRepository, InMemoryAuditStore
from neurosphere_core.auth.scope import Role
from neurosphere_core.catalog.repo import InMemoryCatalogRepository
from neurosphere_core.hitl import (
    DecisionLog,
    HitlService,
    InMemoryDecisionStore,
    InMemoryHitlStore,
    ReviewPolicyRegistry,
)
from neurosphere_core.incidents import (
    AlertSignal,
    IncidentStores,
    build_rule,
    in_memory_incident_stores,
    open_or_append,
)
from neurosphere_core.incidents.service import IncidentService
from neurosphere_core.scope import IdentityScope
from pydantic import SecretStr

STEWARD: Final = "00000000-0000-4000-8000-0000000000c1"
CHECKER: Final = "00000000-0000-4000-8000-0000000000c2"
ANALYST: Final = "00000000-0000-4000-8000-0000000000c3"
ADMIN: Final = "00000000-0000-4000-8000-0000000000c4"
VIEWER: Final = "00000000-0000-4000-8000-0000000000c5"
OUTSIDER: Final = "00000000-0000-4000-8000-0000000000c6"
CUSTOMER: Final = "contoso"
BASE: Final = "/api/v1/incidents"
ACTIONS: Final = "/api/v1/actions"
REPOSITORY: Final = "example-org/ns-tickets"
VAULT_REF: Final = "https://example-vault.vault.azure.net/secrets/github-issues-test"
BEARER: Final = "test-bearer-" + "y" * 12
FIN_AGENT: Final = "commercial:contoso:foundry:agent:claims-bot"
OPS_AGENT: Final = "commercial:contoso:foundry:agent:ops-bot"
KEY: Final = "ticket-request-0001"
_EXAMPLES: Final = "packages/contracts/schemas/catalog/v1/examples"


def _ids(prefix: str) -> Callable[[], str]:
    counter = itertools.count(1)
    return lambda: f"{prefix}-{next(counter):012d}"


class StaticReader:
    """The worker Key Vault reader shape (a synthetic value, never printed)."""

    async def read(self, reference: Any) -> SecretStr:
        return SecretStr(BEARER)


@dataclass
class FakeGitHub:
    """Issues of one repository; enough of G1/G2/G3 for the flow."""

    issues: dict[int, dict[str, Any]] = field(default_factory=dict)
    comments: dict[int, list[str]] = field(default_factory=dict)
    calls: list[tuple[str, str]] = field(default_factory=list)
    bodies: list[str] = field(default_factory=list)
    drop_after_create: bool = False

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self._handle)

    def _handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.calls.append((request.method, path))
        self.bodies.append(request.content.decode("utf-8") if request.content else "")
        if path == "/search/issues":
            marker = re.search(r'"(nsticket[0-9a-f]{32})"', request.url.params.get("q", ""))
            items = [
                {"number": n}
                for n, i in self.issues.items()
                if marker and marker.group(1) in (i.get("body") or "")
            ]
            return httpx.Response(200, json={"items": items})
        if request.method == "POST" and path == f"/repos/{REPOSITORY}/issues":
            payload = json.loads(request.content)
            number = 100 + len(self.issues) + 1
            issue = {
                "number": number,
                "title": payload["title"],
                "body": payload["body"],
                "labels": [],
                "state": "open",
                "state_reason": None,
            }
            self.issues[number] = issue
            response = httpx.Response(201, json=issue)
            if self.drop_after_create:
                del self.issues[number]
            return response
        match = re.fullmatch(rf"/repos/{REPOSITORY}/issues/(\d+)(/comments)?", path)
        issue = self.issues.get(int(match.group(1))) if match else None
        if match is None or issue is None:
            return httpx.Response(404, json={"message": "Not Found"})
        if match.group(2):
            self.comments.setdefault(issue["number"], []).append(
                json.loads(request.content)["body"]
            )
            return httpx.Response(201, json={"id": 1})
        if request.method == "PATCH":
            issue.update(json.loads(request.content))
        return httpx.Response(200, json=issue)


def _agent(identifier: str, domain: str) -> Agent:
    root = Path(__file__).resolve().parents[4] / _EXAMPLES
    path = root / "agent.minimal-and-typical.json"
    if not path.exists():
        path = root / "valid" / "agent.minimal-and-typical.json"
    raw = json.loads(path.read_text(encoding="utf-8"))
    raw.update(
        id=identifier,
        customer_id=CUSTOMER,
        domain_id=domain,
        current_version_id=None,
        external_agent_id=None,
        version=1,
        etag="caller-etag",
        display_name="Agent",
    )
    return Agent.model_validate(raw)


def _seed_scope() -> IdentityScope:
    from neurosphere_contracts.scope.v1.identity_scope import IdentityScope as ContractScope

    payload: dict[str, Any] = {
        "schema_version": "1.0.0",
        "cloud": "commercial",
        "customer_id": CUSTOMER,
        "principal": {
            "principal_id": "commercial:contoso:idp:person:p1",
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


@dataclass
class TicketWorld:
    h: Harness
    audit: AuditRepository
    audit_store: InMemoryAuditStore
    stores: IncidentStores
    service: IncidentService
    denials: RecordingDenials
    actions: ActionService
    intents: InMemoryIntentStore
    control: InMemoryExecutionControl
    auditor: RecordingActionAuditor
    registry: WriteTargetRegistry
    github: FakeGitHub
    rechecker: GrantTablePermissionRechecker

    def auth(self, who: str | None, **extra: str) -> dict[str, str]:
        headers = dict(self.h.auth(who)) if who else {}
        headers.update(extra)
        return headers

    def get(self, who: str | None, path: str, **params: Any) -> Any:
        return self.h.client.get(path, headers=self.auth(who), params=params or None)

    def post(self, who: str | None, path: str, body: Any = None, etag: str | None = None) -> Any:
        headers = self.auth(who, **({"If-Match": etag} if etag else {}))
        return self.h.client.post(path, json=body if body is not None else {}, headers=headers)

    def now(self) -> datetime:
        return datetime.fromtimestamp(self.h.clock.now, UTC)

    def seed(
        self, *, domain: str = FINANCE, subject: str = FIN_AGENT, name: str = "Violations"
    ) -> str:
        rule = build_rule(
            {
                "display_name": name,
                "domain_id": domain,
                "source": "policy_violation",
                "conditions": {
                    "min_severity": "medium",
                    "count_threshold": 1,
                    "window_minutes": 60,
                },
                "on_match": "notify_and_open_incident",
                "enabled": True,
                "severity": "high",
                "cooldown_minutes": 15,
            },
            alert_rule_id="r1",
            version=1,
            cloud="commercial",
            customer_id=CUSTOMER,
        )
        asyncio.run(self.stores.rules.create(rule))
        signal = AlertSignal(
            source="policy_violation",
            cloud="commercial",
            customer_id=CUSTOMER,
            domain_id=domain,
            subject_id=subject,
            severity="high",
            observed_at=self.now(),
            dedup_key=f"violation:{subject}",
            evidence=(("policy_violation", "violation-1"),),
            affected_entity_ids=(subject,),
        )
        outcome = asyncio.run(
            open_or_append(self.stores.incidents, rule, subject, [signal], self.now())
        )
        assert outcome.stored is not None
        return outcome.stored.incident.incident_id.root

    def tickets(self, incident_id: str) -> str:
        return f"{BASE}/{incident_id}/tickets"

    def draft(self, who: str | None, incident_id: str, **body: Any) -> Any:
        payload = {"idempotency_key": KEY, **body}
        return self.post(who, f"{self.tickets(incident_id)}/draft", payload)

    def intent_path(self, intent_id: str, domain: str = FINANCE) -> str:
        return f"{ACTIONS}/domains/{domain}/intents/{intent_id}"

    def audit_text(self) -> str:
        store = self.audit_store
        docs: list[dict[str, Any]] = []
        for chain in sorted({chain for (chain, _doc) in store._docs}):  # pyright: ignore[reportPrivateUsage]
            docs.extend(store.raw_documents(chain))
        return json.dumps(docs, sort_keys=True) + "\n".join(repr(e) for e in self.auditor.events)

    def executor(self) -> Any:
        from neurosphere_workers.actions.executor import ActionExecutor

        return ActionExecutor(
            self.actions,
            self.registry,
            execution_control=self.control,
            worker_id="exec-tickets-1",
            action_connectors=dict(ACTION_CONNECTORS),
        )

    def key(self, intent_id: str, domain: str = FINANCE) -> IntentKey:
        return IntentKey(customer_id=CUSTOMER, domain_id=domain, intent_id=intent_id)


def settings(**overrides: Any) -> TicketsGithubSettings:
    return TicketsGithubSettings.model_validate(
        {"enabled": True, "repository": REPOSITORY, "credential_uri": VAULT_REF, **overrides}
    )


def build(*, github: bool = True) -> TicketWorld:
    denials = RecordingDenials()
    h = harness(
        policy(STEWARD, role(Role.DOMAIN_STEWARD, FINANCE)),
        policy(CHECKER, role(Role.DOMAIN_STEWARD, FINANCE)),
        policy(ANALYST, role(Role.ANALYST, FINANCE)),
        policy(ADMIN, role(Role.ADMIN, FINANCE, expires_in=86_400)),
        policy(VIEWER, role(Role.VIEWER, FINANCE)),
        policy(OUTSIDER, role(Role.DOMAIN_STEWARD, OPERATIONS)),
        routers={},
        denials=denials,
    )

    def clock() -> datetime:
        return datetime.fromtimestamp(h.clock.now, UTC)

    audit_store = InMemoryAuditStore()
    audit = AuditRepository(audit_store, id_factory=_ids("33333333-3333-4333-8333"))
    h.app.state.audit_repository = audit
    stores = in_memory_incident_stores()
    service = IncidentService(stores, audit, assignees=GrantTablePermissionRechecker(), clock=clock)
    configure_incidents(h.app, service, None)

    rechecker = GrantTablePermissionRechecker()
    for who in (STEWARD, CHECKER):
        for permission in (
            "action.propose",
            "action.execute",
            "action.approve",
            "incident.manage",
        ):
            rechecker.grant(principal_id_for(who), CUSTOMER, FINANCE, permission)
    intents = InMemoryIntentStore()
    control = InMemoryExecutionControl()
    auditor = RecordingActionAuditor()
    actions = ActionService(
        intents,
        auditor=auditor,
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
    fake = FakeGitHub()
    if github:
        names = build_ticket_targets(
            registry,
            cloud="commercial",
            settings=settings(),
            secret_reader=StaticReader(),
            transport=fake.transport(),
        )
        assert names == ("github-issues",)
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
    asyncio.run(repo.create_entity(_seed_scope(), _agent(FIN_AGENT, FINANCE)))
    asyncio.run(repo.create_entity(_seed_scope(), _agent(OPS_AGENT, OPERATIONS)))
    h.app.state.catalog_repository = repo
    return TicketWorld(
        h=h,
        audit=audit,
        audit_store=audit_store,
        stores=stores,
        service=service,
        denials=denials,
        actions=actions,
        intents=intents,
        control=control,
        auditor=auditor,
        registry=registry,
        github=fake,
        rechecker=rechecker,
    )
