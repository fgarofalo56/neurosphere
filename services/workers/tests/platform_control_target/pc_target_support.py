"""Synthetic world for the platform-control connector tests (in-memory stores, no I/O).

One :class:`World` holds every store the five kinds touch, a draft AgentVersion, a draft
governance policy, an ``audit`` enforcement binding, a proposed capture policy and the worker's
own steward scope. :class:`Harness` adds the real ``ActionService`` and drives an intent of any
kind to ``executing`` through confirmation and a maker-checker approval, recording the review
item and the effective decision the executor reads the approval from.
"""

from __future__ import annotations

import copy
import hashlib
import itertools
import json
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from neurosphere_contracts.actions.v1.action_intent import PrerequisiteResult, ProposedDiff
from neurosphere_contracts.actions.v1.target_ref import TargetRef
from neurosphere_contracts.catalog.v1.agent_version import AgentVersion
from neurosphere_contracts.scope.v1.identity_scope import IdentityScope as ContractScope
from neurosphere_core.actions import (
    ActionCaller,
    ActionService,
    DraftRequest,
    GrantTablePermissionRechecker,
    InMemoryExecutionControl,
    InMemoryIntentStore,
    IntentKey,
    RecordingActionAuditor,
    StoredIntent,
)
from neurosphere_core.actions.platform_control import (
    InMemoryPriorStateStore,
    agent_version_target,
    agent_version_target_version,
    build_approve_diff,
    build_suspend_diff,
    capture_change_diff,
    capture_change_target,
    capture_change_target_version,
)
from neurosphere_core.audit import AuditRepository, InMemoryAuditStore
from neurosphere_core.catalog.repo import InMemoryCatalogRepository
from neurosphere_core.governance.policy import (
    InMemoryBindingStore,
    InMemoryPolicyDefinitionStore,
    InMemoryViolationStore,
    PolicyLifecycle,
    StoredBinding,
    StoredPolicy,
    mode_change_diff,
    mode_change_target,
    mode_change_target_version,
    publish_diff,
    publish_target,
    publish_target_version,
)
from neurosphere_core.governance.policy.rules import (
    RuleContext,
    RuleEvaluatorRegistry,
    RuleOutcome,
)
from neurosphere_core.governance.policy.validation import validate_draft
from neurosphere_core.hitl import ImmutableDecision, ReviewItem
from neurosphere_core.interactions.policy import parse_capture_policy
from neurosphere_core.interactions.policy_store import InMemoryCapturePolicyStore
from neurosphere_core.scope import IdentityScope
from neurosphere_workers.actions.platform_control import (
    PlatformControlConnector,
    PlatformControlStores,
    build_platform_control_target,
)

CUSTOMER = "acme"
CLOUD = "commercial"
DOMAIN = f"{CLOUD}:{CUSTOMER}:neurosphere:domain:support"
OTHER_DOMAIN = f"{CLOUD}:{CUSTOMER}:neurosphere:domain:finance"
CAPTURE_ID = "support-capture"
PUBLISH_POLICY = "pii-guard"
BINDING_POLICY = "tool-guard"
KINDS = (
    "agent_version_approve",
    "agent_version_suspend",
    "capture_policy_change",
    "governance_policy_publish",
    "enforcement_mode_change",
)
_SCHEMAS = Path(__file__).resolve().parents[4] / "packages" / "contracts" / "schemas"
_ids = itertools.count(1)


def synthetic_id() -> str:
    """A lowercase UUID that is obviously synthetic (a counter in the low bits)."""
    return str(uuid.UUID(int=0x7000 + next(_ids)))


def pseudonym(char: str) -> str:
    return f"p-{char * 64}"


def person(char: str) -> str:
    return f"{CLOUD}:{CUSTOMER}:entra:person:{pseudonym(char)}"


MAKER_ID = person("b")
APPROVER_ID = person("c")


def make_scope(
    domains: Sequence[str] = (DOMAIN,), *, role: str = "domain_steward", char: str = "a"
) -> IdentityScope:
    """The worker's own derived (managed identity) scope."""
    payload: dict[str, Any] = {
        "schema_version": "1.0.0",
        "cloud": CLOUD,
        "customer_id": CUSTOMER,
        "principal": {
            "principal_id": f"{CLOUD}:{CUSTOMER}:entra:principal:{pseudonym(char)}",
            "principal_pseudonym": pseudonym(char),
            "principal_kind": "managed_identity",
        },
        "roles": [{"role": role, "domain_ids": list(domains)}],
        "allowed_domains": list(domains),
        "allowed_resources": [],
        "policy_version": "v1",
        "derived_at": "2026-01-01T00:00:00Z",
        "scope_hash": "sha256:" + hashlib.sha256(f"{role}{char}".encode()).hexdigest(),
    }
    return IdentityScope._from_verified_contract(ContractScope.model_validate(payload))


class FixedScopes:
    """The worker ``ScopeProvider`` returning one scope (or raising ``error``)."""

    def __init__(self, scope: IdentityScope) -> None:
        self.scope = scope
        self.error: Exception | None = None

    async def get(self) -> IdentityScope:
        if self.error is not None:
            raise self.error
        return self.scope


class Clock:
    """Strictly increasing wall clock (audit chains need ordered timestamps)."""

    def __init__(self) -> None:
        self.now = datetime.now(UTC)

    def __call__(self) -> datetime:
        self.now += timedelta(milliseconds=5)
        return self.now


class CannedEvaluator:
    """A rule evaluator that finds nothing (publish only needs the kind to be available)."""

    def __init__(self, kind: str) -> None:
        self._kind = kind

    @property
    def kind(self) -> str:
        return self._kind

    async def evaluate(self, ctx: RuleContext, policy: Any, rule: Any) -> RuleOutcome:
        return RuleOutcome(kind=self._kind)


_PII_RULE: dict[str, Any] = {
    "rule_id": "pii-read",
    "kind": "data_sensitivity_access",
    "severity": None,
    "applies_to": {"entity_types": [], "tags": [], "environments": [], "entity_ids": []},
    "params": {
        "sensitivity_categories": ["pii"],
        "access": "read",
        "allowed_when": "agent_version_approved",
    },
}


def policy_draft(policy_id: str, *, all_kinds: bool = False) -> dict[str, Any]:
    path = _SCHEMAS / "policy" / "v1" / "examples" / "valid" / "policy-definition.all-kinds.json"
    body = json.loads(path.read_text(encoding="utf-8"))
    body.update(
        {
            "policy_id": policy_id,
            "policy_version": 1,
            "previous_version": None,
            "cloud": CLOUD,
            "customer_id": CUSTOMER,
            "domain_id": DOMAIN,
            "status": "draft",
            "mode": "audit",
            "created_by": MAKER_ID,
            "published_at": None,
            "published_intent_id": None,
            "published_audit_id": None,
            "display_name": "No unapproved agent reads PII",
        }
    )
    body.pop("content_sha256", None)
    if not all_kinds:
        body["rules"] = [copy.deepcopy(_PII_RULE)]
    return body


def agent_version_doc(name: str = "support-bot/v3") -> AgentVersion:
    path = (
        _SCHEMAS
        / "catalog"
        / "v1"
        / "examples"
        / "valid"
        / "agent_version.minimal-and-typical.json"
    )
    raw = json.loads(path.read_text(encoding="utf-8"))
    raw.update(
        id=f"{CLOUD}:{CUSTOMER}:foundry:agent_version:{name}",
        customer_id=CUSTOMER,
        domain_id=DOMAIN,
        agent_id=f"{CLOUD}:{CUSTOMER}:foundry:agent:support-bot",
        lifecycle_status="draft",
        version=1,
        etag="caller-etag",
        approval=None,
    )
    return AgentVersion.model_validate(raw)


def capture_doc() -> dict[str, Any]:
    return {
        "schema_version": "1.2.0",
        "capture_policy_id": CAPTURE_ID,
        "version": 1,
        "previous_version": None,
        "display_name": "Support bot capture",
        "cloud": CLOUD,
        "customer_id": CUSTOMER,
        "domain_id": DOMAIN,
        "source_ids": ["otel-gateway"],
        "parts": ["prompt", "response"],
        "detector_set_version": "detectors-1.0",
        "customer_dictionary_ids": [],
        "redaction_mode": "redact_all_detections",
        "kept_categories": [],
        "sampling": {"rate": 1.0, "max_per_minute": 120},
        "max_part_chars": 8192,
        "retention_class": "interaction_default",
        "retention_days": 90,
        "state": "proposed",
        "approved_intent_id": None,
        "approved_audit_id": None,
        "effective_from": None,
    }


@dataclass(frozen=True, slots=True)
class Change:
    """One intent's exact kind, target, target version and diff."""

    kind: str
    target: TargetRef
    target_version: str
    diff: ProposedDiff


@dataclass
class World:
    scope: IdentityScope
    scopes: FixedScopes
    catalog: InMemoryCatalogRepository
    policies: InMemoryPolicyDefinitionStore
    bindings: InMemoryBindingStore
    lifecycle: PolicyLifecycle
    capture: InMemoryCapturePolicyStore
    snapshots: InMemoryPriorStateStore
    audit: AuditRepository
    agent: AgentVersion
    policy: StoredPolicy
    binding: StoredBinding
    connector: PlatformControlConnector
    violations: InMemoryViolationStore

    def stores(self) -> PlatformControlStores:
        return PlatformControlStores(
            policies=self.policies,
            bindings=self.bindings,
            lifecycle=self.lifecycle,
            capture_policies=self.capture,
            catalog=self.catalog,
            snapshots=self.snapshots,
            audit=self.audit,
            scopes=self.scopes,
            deployment_cloud=CLOUD,
            violations=self.violations,
        )

    def change(self, kind: str) -> Change:
        if kind == "agent_version_approve":
            return Change(
                kind,
                agent_version_target(self.agent),
                agent_version_target_version(self.agent),
                build_approve_diff("draft"),
            )
        if kind == "agent_version_suspend":
            return Change(
                kind,
                agent_version_target(self.agent),
                agent_version_target_version(self.agent),
                build_suspend_diff("draft", "policy_violation"),
            )
        if kind == "capture_policy_change":
            return Change(
                kind,
                capture_change_target(CLOUD, CUSTOMER, CAPTURE_ID),
                capture_change_target_version(1),
                capture_change_diff("activate", 1),
            )
        if kind == "governance_policy_publish":
            policy = self.policy.policy
            return Change(
                kind,
                publish_target(policy),
                publish_target_version(policy),
                publish_diff("publish", policy),
            )
        binding = self.binding
        return Change(
            kind,
            mode_change_target(binding.binding),
            mode_change_target_version(binding.version),
            mode_change_diff(binding.binding, "enforce"),
        )


async def make_world(
    scope: IdentityScope | None = None, *, violations: InMemoryViolationStore | None = None
) -> World:
    worker = scope or make_scope()
    seeding = make_scope((DOMAIN, OTHER_DOMAIN), char="d")
    clock = Clock()
    catalog = InMemoryCatalogRepository()
    agent = await catalog.create_entity(seeding, agent_version_doc())
    assert isinstance(agent, AgentVersion)
    policies = InMemoryPolicyDefinitionStore()
    bindings = InMemoryBindingStore(cloud=CLOUD)
    audit = AuditRepository(InMemoryAuditStore(), clock=clock)
    rules = RuleEvaluatorRegistry()
    rules.register(CannedEvaluator("data_sensitivity_access"))  # type: ignore[arg-type]
    lifecycle = PolicyLifecycle(policies, bindings, audit, rules, catalog, clock=clock)
    stored_policy = await policies.create_draft(policy_draft(PUBLISH_POLICY))
    made = await bindings.ensure_bindings(
        validate_draft(policy_draft(BINDING_POLICY, all_kinds=True)),
        ["tool_call"],
        "audit",
        updated_by=MAKER_ID,
    )
    capture = InMemoryCapturePolicyStore()
    await capture.create(parse_capture_policy(capture_doc()))
    snapshots = InMemoryPriorStateStore()
    scopes = FixedScopes(worker)
    violation_store = violations if violations is not None else InMemoryViolationStore()
    connector = build_platform_control_target(
        policies=policies,
        bindings=bindings,
        lifecycle=lifecycle,
        capture_policies=capture,
        catalog=catalog,
        snapshots=snapshots,
        audit=audit,
        scopes=scopes,
        deployment_cloud=CLOUD,
        clock=clock,
        violations=violation_store,
    )
    return World(
        scope=worker,
        scopes=scopes,
        catalog=catalog,
        policies=policies,
        bindings=bindings,
        lifecycle=lifecycle,
        capture=capture,
        snapshots=snapshots,
        audit=audit,
        agent=agent,
        policy=stored_policy,
        binding=made[0],
        connector=connector,
        violations=violation_store,
    )


# -- the approval the executor reads ------------------------------------------------------------


def _actor(char: str) -> dict[str, Any]:
    return {"principal_pseudonym": pseudonym(char), "principal_kind": "user", "on_behalf_of": None}


def caller(principal_id: str, char: str) -> ActionCaller:
    return ActionCaller.model_validate(
        {
            "principal_id": principal_id,
            "actor": _actor(char),
            "scope_hash": "sha256:" + char * 64,
            "correlation_id": "corr-pc-test",
            "channel": "rest",
        }
    )


@dataclass
class FakeApprovals:
    """The ``ApprovalRecords`` slice of ``HitlService`` over in-memory items and decisions."""

    items: dict[str, ReviewItem] = field(default_factory=dict)
    decided: dict[str, list[ImmutableDecision]] = field(default_factory=dict)
    #: decision id -> the id of its audit record (removing one simulates an unaudited approval)
    audit_ids: dict[str, str] = field(default_factory=dict)
    error: Exception | None = None
    reads: int = 0

    async def get(self, item_id: str) -> ReviewItem | None:
        self.reads += 1
        if self.error is not None:
            raise self.error
        return self.items.get(item_id)

    async def decisions(self, item_id: str) -> list[ImmutableDecision]:
        return list(self.decided.get(item_id, []))

    async def decision_audit_id(self, item: ReviewItem, decision: ImmutableDecision) -> str | None:
        return self.audit_ids.get(decision.decision_id.root)

    def record(
        self, stored: StoredIntent, *, decision: str = "approved", reviewer: str = "c"
    ) -> tuple[str, str]:
        """Record an item and its effective decision for ``stored``; returns (item, decision)."""
        assert stored.review_item_id is not None
        confirmation = stored.intent.confirmation_hash
        assert confirmation is not None
        item_id = stored.review_item_id
        decision_id = synthetic_id()
        self.audit_ids[decision_id] = synthetic_id()
        now = datetime.now(UTC)
        self.items[item_id] = ReviewItem.model_validate(
            {
                "item_id": item_id,
                "kind": "maker_checker",
                "state": "approved",
                "cloud": CLOUD,
                "customer_id": CUSTOMER,
                "domain_id": stored.domain_id,
                "subject_ref": stored.intent.target.canonical_id,
                "action_kind": stored.intent.action_kind,
                "intent_id": stored.intent_id,
                "confirmation_hash": confirmation.root,
                "maker_principal_id": MAKER_ID,
                "maker": _actor("b"),
                "created_at": now,
                "sla_due_at": now + timedelta(days=1),
                "expires_at": now + timedelta(days=2),
                "decision_id": decision_id,
                "decided_at": now,
                "policy_version": "v1",
            }
        )
        self.decided[item_id] = [
            ImmutableDecision.model_validate(
                {
                    "schema_version": "1.0.0",
                    "decision_id": decision_id,
                    "review_item_id": item_id,
                    "review_kind": "maker_checker",
                    "intent_id": stored.intent_id,
                    "approved_confirmation_hash": confirmation.root,
                    "reviewer": _actor(reviewer),
                    "maker": _actor("b"),
                    "self_approval_allowed": False,
                    "decision": decision,
                    "reason": "checked the exact change",
                    "policy_version": "v1",
                    "decided_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "correlation_id": "corr-pc-test",
                }
            )
        ]
        return item_id, decision_id


_PASSED = PrerequisiteResult.model_validate(
    {
        "check_id": "actor_permission",
        "status": "passed",
        "detail": None,
        "evaluated_at": "2026-11-29T12:00:00Z",
        "evidence_ids": [],
    }
)


@dataclass
class Harness:
    """The real ``ActionService`` plus an approval record per intent."""

    store: InMemoryIntentStore = field(default_factory=InMemoryIntentStore)
    auditor: RecordingActionAuditor = field(default_factory=RecordingActionAuditor)
    rechecker: GrantTablePermissionRechecker = field(default_factory=GrantTablePermissionRechecker)
    control: InMemoryExecutionControl = field(default_factory=InMemoryExecutionControl)
    approvals: FakeApprovals = field(default_factory=FakeApprovals)
    service: ActionService = field(init=False)

    def __post_init__(self) -> None:
        self.service = ActionService(
            self.store,
            auditor=self.auditor,
            rechecker=self.rechecker,
            execution_control=self.control,
        )
        self.rechecker.grant(MAKER_ID, CUSTOMER, DOMAIN, "action.execute")
        self.rechecker.grant(APPROVER_ID, CUSTOMER, DOMAIN, "action.approve")

    async def approved(
        self,
        change: Change,
        *,
        record: bool = True,
        evidence: Sequence[str] = (),
    ) -> IntentKey:
        """Draft -> validated -> confirmed (approval required) -> approved -> ``executing``."""
        maker = caller(MAKER_ID, "b")
        drafted = await self.service.draft(
            maker,
            DraftRequest.model_validate(
                {
                    "action_kind": change.kind,
                    "target": change.target.model_dump(mode="json"),
                    "target_version": change.target_version,
                    "proposed_diff": change.diff.model_dump(
                        mode="json", by_alias=True, exclude_unset=True
                    ),
                    "evidence": [
                        {"evidence_id": ref, "kind": "policy", "ref": ref, "observed_at": None}
                        for ref in evidence
                    ],
                    "idempotency_key": f"pc-test-key-{change.kind}-{next(_ids):04d}",
                    "channel": "rest",
                    "dry_run": False,
                }
            ),
            customer_id=CUSTOMER,
            domain_id=DOMAIN,
        )
        validated = await self.service.record_validation(drafted.stored.key, maker, [_PASSED])
        presented = await self.service.present_confirmation(validated.key, maker)
        bound = presented.intent.confirmation_hash
        assert bound is not None
        waiting = await self.service.confirm(
            presented.key,
            maker,
            confirmation_hash=bound.root,
            current_target_version=presented.intent.target_version,
            requires_approval=True,
            advisory=False,
        )
        assert waiting.state == "awaiting_approval"
        await self.service.link_review_item(waiting.key, synthetic_id())
        done = await self.service.apply_approval(
            waiting.key,
            caller(APPROVER_ID, "c"),
            approved=True,
            approved_confirmation_hash=bound.root,
            current_target_version=presented.intent.target_version,
        )
        assert done.state == "executing"
        if record:
            self.approvals.record(done)
        return done.key

    async def current(self, key: IntentKey) -> StoredIntent:
        return await self.service.get(key)
