"""PRP-130 item 7: campaign -> reminder -> overdue -> review -> waive / attest -> rule resolves.

One local flow over the real service, the real worker engine, the real catalog directory and the
real ``required_attestation`` evaluator, all in memory with a local notification sink. Not marked
``integration``: it needs no emulator, so the CI python job runs it (the unit equivalents live in
the core, worker and API suites too).
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from neurosphere_contracts.actions.v1.actor import Actor
from neurosphere_contracts.policy.v1.policy_definition import PolicyDefinition
from neurosphere_contracts.scope.v1.identity_scope import IdentityScope as ContractScope
from neurosphere_core.audit import AuditRepository, InMemoryAuditStore
from neurosphere_core.auth.scope import Permission
from neurosphere_core.catalog.attestation import in_memory_attestation_stores
from neurosphere_core.catalog.attestation.directory import CatalogSubjectDirectory
from neurosphere_core.catalog.attestation.rule import RequiredAttestationEvaluator
from neurosphere_core.catalog.attestation.service import AttestationService, CampaignInput
from neurosphere_core.catalog.repo import InMemoryCatalogRepository
from neurosphere_core.catalog.repo.documents import parse_edge, parse_entity
from neurosphere_core.catalog.revisions.store import InMemoryRevisionStore
from neurosphere_core.governance.policy.rules import RuleContext, RunBudget
from neurosphere_core.hitl import (
    DecisionLog,
    HitlService,
    InMemoryDecisionStore,
    InMemoryHitlStore,
    ReviewPolicyRegistry,
)
from neurosphere_core.scope import IdentityScope
from neurosphere_workers.attestation.engine import AttestationEngine
from neurosphere_workers.attestation.stamp import CatalogOwnerStamper

CUSTOMER = "acme"
DOMAIN = f"commercial:{CUSTOMER}:neurosphere:domain:d1"
ROOT = Path(__file__).resolve().parents[3]
VALID = ROOT / "packages/contracts/schemas/catalog/v1/examples/valid"
POLICIES = ROOT / "packages/contracts/schemas/policy/v1/examples/valid"
T0 = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
DUE = datetime(2026, 12, 20, tzinfo=UTC)


def person(char: str) -> str:
    return f"commercial:{CUSTOMER}:entra:person:p-{char * 64}"


def scope(char: str, role: str, kind: str = "user") -> IdentityScope:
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
        "roles": [{"role": role, "domain_ids": [DOMAIN]}],
        "allowed_domains": [DOMAIN],
        "allowed_resources": [],
        "policy_version": "v1",
        "derived_at": "2026-01-01T00:00:00Z",
        "scope_hash": "sha256:" + hashlib.sha256(char.encode()).hexdigest(),
    }
    return IdentityScope._from_verified_contract(ContractScope.model_validate(payload))


STEWARD = scope("3", "domain_steward")
CURATOR = scope("4", "domain_steward")
OWNER_A = scope("1", "viewer")
OWNER_B = scope("2", "viewer")
WORKER = scope("9", "viewer", kind="service_principal")


def _example(name: str) -> dict[str, Any]:
    return json.loads((VALID / name).read_text(encoding="utf-8"))


def _agent(name: str) -> Any:
    raw = _example("agent.minimal-and-typical.json")
    raw.update(
        id=f"commercial:{CUSTOMER}:foundry:agent:{name}",
        current_version_id=f"commercial:{CUSTOMER}:foundry:agent_version:{name}/v1",
        customer_id=CUSTOMER,
        domain_id=DOMAIN,
        version=1,
        etag="e",
        lifecycle_status="active",
    )
    return parse_entity(raw)


def _owner(name: str, char: str) -> Any:
    raw = _example("owner.minimal-and-typical.json")
    raw.update(
        id=f"commercial:{CUSTOMER}:foundry:owner:{name}",
        customer_id=CUSTOMER,
        domain_id=DOMAIN,
        version=1,
        etag="e",
        owner_kind="person",
        principal_id=person(char),
        recertified_at=None,
        recertify_by=None,
        lifecycle_status="active",
    )
    return parse_entity(raw)


def _edge(agent: str, owner: str) -> Any:
    raw = _example("owned_by.asserted.json")
    raw.update(
        id=f"commercial:{CUSTOMER}:neurosphere:owned_by:{agent}-{owner}",
        source_id=f"commercial:{CUSTOMER}:foundry:agent:{agent}",
        target_id=f"commercial:{CUSTOMER}:foundry:owner:{owner}",
        customer_id=CUSTOMER,
        domain_id=DOMAIN,
        version=1,
        etag="e",
    )
    return parse_edge(raw)


class Sink:
    def __init__(self) -> None:
        self.events: list[Any] = []
        self._keys: set[str] = set()

    async def publish(self, event: Any) -> list[Any]:
        if event.dedup_key in self._keys:
            return []
        self._keys.add(event.dedup_key)
        self.events.append(event)
        return [event]


class Scopes:
    async def get(self) -> IdentityScope:
        return WORKER


class Reviewers:
    async def can_review(
        self, principal_id: str, customer_id: str, domain_id: str, permission: Permission
    ) -> bool:
        return principal_id in {person("3"), person("4")}


class Clock:
    def __init__(self) -> None:
        self.now = T0

    def __call__(self) -> datetime:
        return self.now


def _policy() -> PolicyDefinition:
    raw = json.loads((POLICIES / "policy-definition.all-kinds.json").read_text(encoding="utf-8"))
    raw["rules"] = [
        {
            "rule_id": "rule-1",
            "kind": "required_attestation",
            "severity": None,
            "applies_to": {"entity_types": [], "tags": [], "environments": [], "entity_ids": []},
            "params": {"attestation_kind": "agent_attestation", "max_age_days": 90},
        }
    ]
    return PolicyDefinition.model_validate(raw)


def _actor(who: IdentityScope) -> Actor:
    contract = who.to_contract()
    return Actor(
        principal_pseudonym=contract.principal.principal_pseudonym,
        principal_kind=contract.principal.principal_kind,
        on_behalf_of=None,
    )


async def test_campaign_to_waive_and_attest_with_the_rule_following() -> None:
    clock = Clock()
    audit = AuditRepository(InMemoryAuditStore())
    catalog = InMemoryCatalogRepository()
    seed = scope("0", "domain_steward")
    for entity in (
        _agent("bot-a"),
        _agent("bot-b"),
        _owner("owner-a", "1"),
        _owner("owner-b", "2"),
    ):
        await catalog.create_entity(seed, entity)
    await catalog.put_edge(seed, _edge("bot-a", "owner-a"), None)
    await catalog.put_edge(seed, _edge("bot-b", "owner-b"), None)
    stores = in_memory_attestation_stores()
    directory = CatalogSubjectDirectory(catalog, InMemoryRevisionStore())
    service = AttestationService(stores, audit, directory, clock=clock)
    hitl = HitlService(
        InMemoryHitlStore(),
        DecisionLog(audit, InMemoryDecisionStore()),
        audit,
        ReviewPolicyRegistry(),
        Reviewers(),
    )
    sink = Sink()
    engine = AttestationEngine(
        stores,
        directory,
        Scopes(),
        audit,
        customer_id=CUSTOMER,
        stamper=CatalogOwnerStamper(catalog),
        hitl=hitl,
        publisher=sink,
        clock=clock,
    )

    # A steward creates and activates the campaign.
    made = await service.create_campaign(
        STEWARD,
        DOMAIN,
        CampaignInput(
            campaign_id="q4",
            title="Quarterly review",
            attestation_kind="agent_attestation",
            first_due_at="2026-12-20T00:00:00Z",
            reminder_offsets_days=(7,),
            escalation_days=7,
        ),
        correlation_id="corr-1",
    )
    await service.activate_campaign(STEWARD, DOMAIN, "q4", if_match=made.etag, correlation_id="c")

    # The worker creates one obligation per agent; a rerun creates none.
    assert (await engine.tick()).materialized == 2
    assert (await engine.tick()).materialized == 0

    # A reminder goes to the local sink once.
    clock.now = DUE - timedelta(days=6)
    await engine.tick()
    await engine.tick()
    assert [e.event_class for e in sink.events] == ["attestation_due", "attestation_due"]

    # Past the due date both are overdue with one higher-severity event each.
    clock.now = DUE + timedelta(days=1)
    await engine.tick()
    overdue = [e for e in sink.events if e.event_class == "attestation_overdue"]
    assert len(overdue) == 2 and {e.severity for e in overdue} == {"high"}

    # After the escalation days each overdue obligation has exactly one review.
    clock.now = DUE + timedelta(days=8)
    assert (await engine.tick()).escalated == 2
    assert (await engine.tick()).escalated == 0
    by_agent = {
        s.obligation.subject_id.rsplit(":", 1)[1]: s.obligation
        for s in await stores.attestations.list(CUSTOMER, DOMAIN)
    }
    # The rule: both agents are in violation.
    evaluator = RequiredAttestationEvaluator(catalog, stores)
    ctx = RuleContext(
        scope=STEWARD, domain_ids=(DOMAIN,), now=clock.now, budget=RunBudget.start(100, 30.0)
    )
    policy = _policy()
    first = await evaluator.evaluate(ctx, policy, policy.rules[0])
    assert len(first.findings) == 2

    # A curator approves the review of bot-a: it is waived, which does not satisfy the rule.
    item_id = by_agent["bot-a"].meta.review_item_id or ""
    await hitl.decide(
        item_id,
        person("4"),
        _actor(CURATOR),
        "approved",
        "reviewed",
        None,
        clock.now,
        "corr-decide",
        scope_hash=CURATOR.scope_hash,
    )
    assert (await engine.tick()).waived == 1

    # bot-b's owner attests late: the obligation is attested and the rule resolves for it.
    b = by_agent["bot-b"]
    stored_b = await stores.attestations.get(CUSTOMER, DOMAIN, b.attestation_id)
    assert stored_b is not None
    await service.attest(
        OWNER_B,
        DOMAIN,
        b.attestation_id,
        "config_reviewed",
        (),
        if_match=stored_b.etag,
        correlation_id="corr-attest",
    )
    ctx = RuleContext(
        scope=STEWARD, domain_ids=(DOMAIN,), now=clock.now, budget=RunBudget.start(100, 30.0)
    )
    after = await evaluator.evaluate(ctx, policy, policy.rules[0])
    assert {f.subject_id.rsplit(":", 1)[1] for f in after.findings} == {"bot-a"}
    states = {
        s.obligation.subject_id.rsplit(":", 1)[1]: s.obligation.status
        for s in await stores.attestations.list(CUSTOMER, DOMAIN)
    }
    assert states == {"bot-a": "waived", "bot-b": "attested"}

    # No name, title or note reached a notification or an audit record.
    text = repr(sink.events) + json.dumps(
        [json.loads(r) for r in audit._store._docs.values()]  # type: ignore[attr-defined]
    )
    assert "Quarterly" not in text
