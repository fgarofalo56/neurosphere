"""Synthetic world for the governance trail tests (PRP-109 item 2). No network, synthetic ids.

Composes the PRP-105 governance harness (REAL authz and governance builders over in-memory
stores) and fills, through the stores' own APIs, the facts of one complete north-star chain: an
approved agent version, captured and classified interactions, a violation with its audit records,
a delivered notification, a maker-checker suspension that was verified, and the resolution.
``Include`` switches one source off at a time. All UUIDs are generated at run time.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any, Final

import pytest
from govpolicy_api_harness import (  # pyright: ignore[reportMissingImports]
    FINANCE,
    STEWARD,
    GovWorld,
)
from neurosphere_api.audit.search_store import RepositoryAuditSearchStore
from neurosphere_contracts.catalog.v1.agent_version import AgentVersion
from neurosphere_contracts.interactions.v1.interaction_record import InteractionRecord
from neurosphere_contracts.notifications.v1.notification import NotificationDelivery
from neurosphere_core.actions.models import ExecutionRecord, StoredIntent
from neurosphere_core.audit import (
    AuditContext,
    AuditRepository,
    build_after,
    make_subject,
    sha256_digest,
)
from neurosphere_core.audit.chains import domain_audit_chain_id
from neurosphere_core.audit.store import InMemoryAuditStore
from neurosphere_core.catalog.repo.memory import InMemoryCatalogRepository
from neurosphere_core.governance.policy import (
    ViolationObservation,
    dedup_key,
    governance_policy_chain_id,
    violation_canonical_id,
)
from neurosphere_core.governance.policy.models import PolicyViolationEvidence, TargetRef
from neurosphere_core.hitl.decisions import ImmutableDecision
from neurosphere_core.interactions import InMemoryInteractionIndex
from neurosphere_core.notifications.outbox import InMemoryOutboxStore
from neurosphere_core.scope import IdentityScope

CUSTOMER: Final = "contoso"
CLOUD: Final = "commercial"
VERSION: Final = f"{CLOUD}:{CUSTOMER}:neurosphere:agent_version:support-bot-v1"
AGENT: Final = f"{CLOUD}:{CUSTOMER}:neurosphere:agent:support-bot"
POLICY_ID: Final = "pii-in-prompts"
RULE_ID: Final = "pii-rule"
MAKER: Final = "maker-pseudonym"
CHECKER: Final = "checker-pseudonym"
WORKER: Final = "policy-worker"
#: Text a stored interaction body carries in these tests; it must never reach a response.
SENTINEL: Final = "synthetic-body-" + uuid.uuid4().hex


@dataclass(frozen=True)
class Include:
    """Which sources exist. ``False`` removes exactly that fact from the world."""

    submit_audit: bool = True
    approve_intent: bool = True
    interactions: bool = True
    findings: bool = True
    delivery: bool = True
    suspend_intent: bool = True
    decision: bool = True
    suspend_succeeded: bool = True
    resolved: bool = True
    open_audit: bool = True
    capture_replays: int = 1
    interaction_count: int = 2
    #: PRP-109 item 4b: the violation names the AGENT (as a content rule over real captures
    #: does) and the interactions carry ``agent_id`` only, never ``agent_version_id``.
    subject_agent: bool = False


class FakeInteractionStore:
    """Metadata index plus a content reader that must never be called."""

    def __init__(self) -> None:
        self.index = InMemoryInteractionIndex()
        self.bodies: dict[str, str] = {}
        self.content_reads = 0

    async def get_metadata(
        self, customer_id: str, domain_id: str, interaction_id: str
    ) -> InteractionRecord | None:
        return await self.index.get(customer_id, domain_id, interaction_id)

    async def read_content(self, *_args: Any, **_kwargs: Any) -> Any:
        self.content_reads += 1
        raise AssertionError("the trail must never read interaction content")


@dataclass
class Seeded:
    world: GovWorld
    violation_id: str
    audit: AuditRepository
    audit_store: InMemoryAuditStore
    interactions: FakeInteractionStore
    interaction_ids: list[str] = field(default_factory=list[str])
    approve_intent_id: str | None = None
    suspend_intent_id: str | None = None
    open_audit_id: str | None = None

    @property
    def domain_chain(self) -> str:
        return domain_audit_chain_id(CUSTOMER, FINANCE)

    @property
    def policy_chain(self) -> str:
        return governance_policy_chain_id(CUSTOMER)


def _stamp(value: datetime) -> str:
    return value.strftime("%Y-%m-%dT%H:%M:%SZ")


def _actor(pseudonym: str) -> dict[str, Any]:
    return {"principal_pseudonym": pseudonym, "principal_kind": "user", "on_behalf_of": None}


async def _append(
    audit: AuditRepository,
    chain: str,
    *,
    operation: str,
    correlation: str,
    canonical: str,
    entity_type: str,
    intent_id: str | None = None,
    actor: str = WORKER,
):
    ctx = AuditContext.model_validate(
        {
            "actor": _actor(actor),
            "scope_hash": sha256_digest({"trail-test": actor}),
            "correlation_id": correlation,
            "operation": operation,
            "channel": "worker",
            "intent_id": intent_id,
        }
    )
    subject = make_subject(canonical, entity_type, state={"synthetic": True})
    return await audit.append(
        chain, build_after(ctx, subject, result="succeeded", verified=True, detail="ok")
    )


async def _noise(audit: AuditRepository, chain: str) -> None:
    """An unrelated record, so gathered records of a chain are not contiguous."""
    await _append(
        audit,
        chain,
        operation="catalog.noise",
        correlation="corr-noise-" + uuid.uuid4().hex[:12],
        canonical=f"{CLOUD}:{CUSTOMER}:neurosphere:agent:noise",
        entity_type="agent",
    )


def _intent(
    *,
    kind: str,
    state: str,
    intent_id: str,
    correlation: str,
    created: datetime,
    evidence: list[str],
    review_item_id: str | None,
    verified: bool,
) -> StoredIntent:
    return StoredIntent.model_validate(
        {
            "intent": {
                "schema_version": "1.0.0",
                "intent_id": intent_id,
                "action_kind": kind,
                "actor": _actor(MAKER),
                "target": {"canonical_id": VERSION, "entity_type": "agent_version"},
                "target_version": '"v1"',
                "proposed_diff": {
                    "format": "json_patch",
                    "operations": [{"op": "replace", "path": "/approval/state", "value": "x"}],
                },
                "prerequisite_results": [],
                "evidence": [
                    {"evidence_id": ref, "kind": "policy", "ref": ref, "observed_at": None}
                    for ref in evidence
                ],
                "confirmation_hash": None,
                "confirmation_expires_at": None,
                "idempotency_key": "trail-" + uuid.uuid4().hex,
                "channel": "rest",
                "state": state,
                "status_reason": None,
                "dry_run": False,
                "correlation_id": correlation,
                "created_at": _stamp(created),
                "state_changed_at": _stamp(created + timedelta(minutes=1)),
            },
            "principal_id": "principal-" + uuid.uuid4().hex[:12],
            "customer_id": CUSTOMER,
            "domain_id": FINANCE,
            "scope_hash": sha256_digest({"trail-test": "intent"}),
            "payload_digest": sha256_digest({"trail-test": intent_id}),
            "review_item_id": review_item_id,
            "execution": ExecutionRecord(phase="done", verify_matched=verified)
            if state in ("succeeded", "failed")
            else None,
        }
    )


def _interaction(
    interaction_id: str, captured: datetime, *, findings: bool, agent_only: bool = False
) -> InteractionRecord:
    return InteractionRecord.model_validate(
        {
            "schema_version": "1.2.0",
            "interaction_id": interaction_id,
            "cloud": CLOUD,
            "customer_id": CUSTOMER,
            "domain_id": FINANCE,
            "source_id": "src-synthetic",
            "event_id": "evt-" + interaction_id[:8],
            "correlation_id": "corr-int-" + interaction_id[:8],
            "capture_source": "edge_push",
            "occurred_at": _stamp(captured),
            "captured_at": _stamp(captured),
            "agent_id": AGENT if agent_only else None,
            "agent_version_id": None if agent_only else VERSION,
            "capture_policy_id": "demo-capture",
            "capture_policy_version": 1,
            "detector_set_version": "detectors-1.0",
            "redaction_state": "redacted" if findings else "not_required",
            "parts": [{"part": "prompt", "char_count": 40, "truncated": False}],
            "content_ref": None,
            "findings_summary": [{"category": "us_ssn", "count": 1, "action": "replaced"}]
            if findings
            else [],
            "expires_at": _stamp(captured + timedelta(days=30)),
        }
    )


def delivery_for(
    canonical: str, source_audit_id: str | None, now: datetime
) -> NotificationDelivery:
    return NotificationDelivery.model_validate(
        {
            "schema_version": "1.0.0",
            "notification_id": str(uuid.uuid4()),
            "cloud": CLOUD,
            "customer_id": CUSTOMER,
            "domain_id": FINANCE,
            "channel_id": "north-star-sink",
            "subscription_id": "steward-sub",
            "event_class": "policy_violation_opened",
            "severity": "high",
            "subject": {"canonical_id": canonical, "entity_type": "policy_violation"},
            "title": "Policy violation opened",
            "link": "/governance/violations",
            "correlation_id": "corr-trail-open",
            "dedup_key": sha256_digest({"trail-test": canonical}),
            "status": "delivered",
            "attempts": 1,
            "last_error_code": None,
            "created_at": _stamp(now),
            "delivered_at": _stamp(now + timedelta(seconds=5)),
            "source_audit_id": source_audit_id,
        }
    )


async def populate(
    world: GovWorld, monkeypatch: pytest.MonkeyPatch, include: Include = Include()
) -> Seeded:
    """Fill the stores for ``include`` and install the components the trail reads."""
    app = world.composed.app
    audit: AuditRepository = app.state.audit_repository
    audit_store = world.audit_store
    interactions = FakeInteractionStore()
    now = datetime.now(UTC)
    base = now - timedelta(hours=2)
    domain_chain = domain_audit_chain_id(CUSTOMER, FINANCE)
    policy_chain = governance_policy_chain_id(CUSTOMER)

    # -- interactions -----------------------------------------------------------------------
    interaction_ids = [str(uuid.uuid4()) for _ in range(include.interaction_count)]
    if include.interactions:
        for interaction_id in interaction_ids:
            record = _interaction(
                interaction_id, base, findings=include.findings, agent_only=include.subject_agent
            )
            await interactions.index.create(record)
            interactions.bodies[interaction_id] = SENTINEL
            await _noise(audit, domain_chain)
            for _ in range(include.capture_replays):
                await _append(
                    audit,
                    domain_chain,
                    operation="interaction.capture",
                    correlation=record.correlation_id,
                    canonical=f"{CLOUD}:{CUSTOMER}:neurosphere:interaction:{interaction_id}",
                    entity_type="interaction",
                    actor="edge-capture",
                )

    # -- the violation (evidence names the interactions) --------------------------------------
    open_correlation = "corr-trail-open"
    observation = ViolationObservation(
        cloud=CLOUD,
        customer_id=CUSTOMER,
        domain_id=FINANCE,
        policy_id=POLICY_ID,
        policy_version=1,
        rule_id=RULE_ID,
        rule_kind="content_rule",
        severity="high",
        subject=TargetRef(canonical_id=AGENT, entity_type="agent")
        if include.subject_agent
        else TargetRef(canonical_id=VERSION, entity_type="agent_version"),
        evidence_class="content_findings",
        evidence=tuple(
            PolicyViolationEvidence.model_validate(
                {
                    "evidence_kind": "interaction_record",
                    "ref": interaction_id,
                    "observed_at": _stamp(base + timedelta(minutes=5)),
                }
            )
            for interaction_id in interaction_ids
        ),
        run_id=str(uuid.uuid4()),
        correlation_id=open_correlation,
    )
    observed = await world.plane.violations.upsert_observed(
        dedup_key(
            POLICY_ID, RULE_ID, AGENT if include.subject_agent else VERSION, "content_findings"
        ),
        observation,
        now=base + timedelta(minutes=10),
    )
    violation_id = observed.stored.violation.violation_id.root
    canonical = violation_canonical_id(CLOUD, CUSTOMER, violation_id)
    seeded = Seeded(
        world=world,
        violation_id=violation_id,
        audit=audit,
        audit_store=audit_store,
        interactions=interactions,
        interaction_ids=interaction_ids,
    )
    if include.open_audit:
        await _noise(audit, policy_chain)
        opened = await _append(
            audit,
            policy_chain,
            operation="govpolicy.violation_open",
            correlation=open_correlation,
            canonical=canonical,
            entity_type="policy_violation",
        )
        seeded.open_audit_id = opened.audit_id.root
        await _noise(audit, policy_chain)

    # -- the approval of the agent version -----------------------------------------------------
    intents = world.intents
    approve_id = str(uuid.uuid4())
    approve_corr = "corr-trail-approve-" + approve_id[:8]
    if include.submit_audit:
        await _append(
            audit,
            domain_chain,
            operation="catalog.approval.submit",
            correlation=approve_corr,
            canonical=VERSION,
            entity_type="agent_version",
            actor=MAKER,
        )
    if include.approve_intent:
        await _noise(audit, domain_chain)
        await intents.create(
            _intent(
                kind="agent_version_approve",
                state="succeeded",
                intent_id=approve_id,
                correlation=approve_corr,
                created=base - timedelta(days=1),
                evidence=[],
                review_item_id=None,
                verified=True,
            )
        )
        seeded.approve_intent_id = approve_id
        for operation in ("hitl.decide.maker_checker", "action.execute"):
            await _append(
                audit,
                domain_chain,
                operation=operation,
                correlation=approve_corr,
                canonical=VERSION,
                entity_type="agent_version",
                intent_id=approve_id,
            )

    # -- the fix ----------------------------------------------------------------------------
    suspend_id = str(uuid.uuid4())
    suspend_corr = "corr-trail-suspend-" + suspend_id[:8]
    review_item_id = str(uuid.uuid4())
    if include.suspend_intent:
        await intents.create(
            _intent(
                kind="agent_version_suspend",
                state="succeeded" if include.suspend_succeeded else "executing",
                intent_id=suspend_id,
                correlation=suspend_corr,
                created=base + timedelta(hours=1),
                evidence=[canonical],
                review_item_id=review_item_id,
                verified=True,
            )
        )
        seeded.suspend_intent_id = suspend_id
        await _noise(audit, domain_chain)
        await _append(
            audit,
            domain_chain,
            operation="action.draft",
            correlation=suspend_corr,
            canonical=VERSION,
            entity_type="agent_version",
            intent_id=suspend_id,
            actor=MAKER,
        )
        if include.suspend_succeeded:
            await _append(
                audit,
                domain_chain,
                operation="action.execute",
                correlation=suspend_corr,
                canonical=VERSION,
                entity_type="agent_version",
                intent_id=suspend_id,
            )
    decisions: list[ImmutableDecision] = []
    if include.suspend_intent and include.decision:
        decision_corr = "corr-trail-decide-" + suspend_id[:8]
        await _append(
            audit,
            domain_chain,
            operation="hitl.decide.maker_checker",
            correlation=decision_corr,
            canonical=f"{CLOUD}:{CUSTOMER}:hitl:review_item:{review_item_id}",
            entity_type="review_item",
            intent_id=suspend_id,
            actor=CHECKER,
        )
        decisions.append(
            ImmutableDecision.model_validate(
                {
                    "schema_version": "1.0.0",
                    "decision_id": str(uuid.uuid4()),
                    "review_item_id": review_item_id,
                    "review_kind": "maker_checker",
                    "intent_id": suspend_id,
                    "approved_confirmation_hash": sha256_digest({"trail-test": "hash"}),
                    "reviewer": _actor(CHECKER),
                    "maker": _actor(MAKER),
                    "self_approval_allowed": False,
                    "decision": "approved",
                    "reason": "synthetic approval",
                    "policy_version": "1",
                    "decided_at": _stamp(base + timedelta(hours=1, minutes=5)),
                    "correlation_id": decision_corr,
                }
            )
        )

    async def decisions_of(item_id: str) -> list[ImmutableDecision]:
        return [d for d in decisions if d.review_item_id.root == item_id]

    monkeypatch.setattr(world.hitl, "decisions", decisions_of)

    # -- notification, resolution ------------------------------------------------------------
    outbox = InMemoryOutboxStore()
    if include.delivery:
        await outbox.create_if_absent(delivery_for(canonical, seeded.open_audit_id, now))
    if include.resolved:
        report = await world.plane.violations.resolve_missing(
            CUSTOMER,
            [FINANCE],
            run_id=str(uuid.uuid4()),
            policy_id=POLICY_ID,
            rule_id=RULE_ID,
            now=now,
        )
        assert [s.violation.violation_id.root for s in report] == [violation_id]
        await _append(
            audit,
            policy_chain,
            operation="govpolicy.violation_resolve",
            correlation="corr-trail-resolve-" + uuid.uuid4().hex[:8],
            canonical=canonical,
            entity_type="policy_violation",
        )

    # -- components the trail reads, installed where the north-star PRPs put them -----------
    app.state.audit_search_store = RepositoryAuditSearchStore(audit)
    app.state.notifications = SimpleNamespace(store=outbox)
    app.state.interaction_explorer = SimpleNamespace(store=interactions)
    return seeded


class ReadableCatalog(InMemoryCatalogRepository):
    """The harness auditor's scope has no catalog domains (the catalog hides every entity from
    it); this catalog reads with ``reader_scope`` instead, as for an auditor who may read it.
    ``None`` keeps the caller's scope (the hidden case)."""

    reader_scope: IdentityScope | None = None

    async def get_entity(self, scope: IdentityScope, entity_id: str) -> Any:
        return await super().get_entity(self.reader_scope or scope, entity_id)


async def install_catalog(
    world: GovWorld, versions: dict[str, tuple[str, str]], *, auditor_reads: bool = True
) -> ReadableCatalog:
    """A catalog holding ``{version_id: (agent_id, domain_id)}`` agent versions, installed where
    the trail router reads it (``app.state.catalog_repository``)."""
    catalog = ReadableCatalog()
    scope = await world.scope_of(STEWARD)
    if auditor_reads:
        catalog.reader_scope = scope
    for version_id, (agent_id, domain_id) in versions.items():
        entity = AgentVersion.model_validate(
            {
                "schema_version": "1.0.0",
                "id": version_id,
                "entity_type": "agent_version",
                "version": 1,
                "etag": '"trail-' + uuid.uuid4().hex[:12] + '"',
                "lifecycle_status": "active",
                "created_at": "2026-10-01T08:00:00Z",
                "updated_at": "2026-10-01T08:00:00Z",
                "cloud": CLOUD,
                "customer_id": CUSTOMER,
                "domain_id": domain_id,
                "agent_id": agent_id,
                "version_label": "v1",
            }
        )
        await catalog.create_entity(scope, entity)
    world.composed.app.state.catalog_repository = catalog
    return catalog


def without(**flags: bool) -> Include:
    """``Include()`` with the named switches turned off (``without(delivery=False)``)."""
    return replace(Include(), **flags)
