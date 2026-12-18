"""Synthetic governance world for the PRP-116 core tool tests (no production data).

Real PRP-105 in-memory stores hold the policies, violations and bindings; the exception service,
the action drafter, the interaction metadata reader and the trail reader are small fakes that
record what they were called with. Every id is generated at runtime.
"""

from __future__ import annotations

import copy
import hashlib
import json
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from neurosphere_contracts.interactions.v1.interaction_record import InteractionRecord
from neurosphere_contracts.scope.v1.identity_scope import IdentityScope as ContractScope
from neurosphere_core.actions import DraftRequest
from neurosphere_core.copilot.tools import (
    CopilotToolDependencies,
    ToolRegistry,
    build_copilot_registry,
)
from neurosphere_core.copilot.tools.governance_ports import (
    GovernanceToolContext,
    GovernanceToolPorts,
    GovernanceTrailView,
    InteractionMetadataQuery,
    TrailStepView,
)
from neurosphere_core.copilot.tools.governance_tools import governance_specs
from neurosphere_core.governance.policy import (
    InMemoryBindingStore,
    InMemoryPolicyDefinitionStore,
    InMemoryViolationStore,
    StoredViolation,
    binding_points_for,
    dedup_key,
)
from neurosphere_core.governance.policy.models import PolicyViolationEvidence, TargetRef
from neurosphere_core.governance.policy.store import ViolationObservation
from neurosphere_core.scope import IdentityScope

CLOUD = "commercial"
CUSTOMER = "acme"
D1 = "commercial:acme:neurosphere:domain:support"
D2 = "commercial:acme:neurosphere:domain:finance"
SUBJECT = "commercial:acme:neurosphere:agent:support-bot"
NOW = datetime(2026, 12, 1, 12, 0, 0, tzinfo=UTC)
EXAMPLES = (
    Path(__file__).resolve().parents[4] / "packages" / "contracts" / "schemas" / "policy" / "v1"
)


def principal_id(hex_char: str, customer: str = CUSTOMER) -> str:
    return f"commercial:{customer}:entra:person:p-{hex_char * 64}"


def make_scope(
    hex_char: str,
    roles: list[tuple[str, list[str], str | None]],
    *,
    customer: str = CUSTOMER,
    cloud: str = CLOUD,
) -> IdentityScope:
    allowed = sorted({d for _, domains, _ in roles for d in domains})
    payload: dict[str, Any] = {
        "schema_version": "1.0.0",
        "cloud": cloud,
        "customer_id": customer,
        "principal": {
            "principal_id": principal_id(hex_char, customer).replace("commercial:", cloud + ":"),
            "principal_pseudonym": f"p-{hex_char * 64}",
            "principal_kind": "user",
        },
        "roles": [
            {"role": role, "domain_ids": domains, **({"expires_at": exp} if exp else {})}
            for role, domains, exp in roles
        ],
        "allowed_domains": allowed,
        "allowed_resources": [],
        "policy_version": "v1",
        "derived_at": "2026-01-01T00:00:00Z",
        "scope_hash": "sha256:" + hashlib.sha256(hex_char.encode()).hexdigest(),
    }
    return IdentityScope._from_verified_contract(  # pyright: ignore[reportPrivateUsage]
        ContractScope.model_validate(payload)
    )


FUTURE = "2027-06-01T00:00:00Z"
PAST = "2026-06-01T00:00:00Z"
STEWARD = make_scope("a", [("domain_steward", [D1], None)])
VIEWER = make_scope("b", [("viewer", [D1], None)])
ANALYST = make_scope("c", [("analyst", [D1], None)])
AUDITOR = make_scope("d", [("security_auditor", [D1], FUTURE)])
OUTSIDER = make_scope("e", [("domain_steward", [D2], None)])
EXPIRED = make_scope("f", [("security_auditor", [D1], PAST), ("viewer", [D2], None)])
OTHER_CUSTOMER = make_scope(
    "7", [("domain_steward", [D1.replace(":acme:", ":globex:")], None)], customer="globex"
)
NO_ROLE = make_scope("8", [])


def policy_draft(policy_id: str = "pii-governance", domain: str = D1) -> dict[str, Any]:
    body = json.loads(
        (EXAMPLES / "examples" / "valid" / "policy-definition.all-kinds.json").read_text(
            encoding="utf-8"
        )
    )
    body = copy.deepcopy(body)
    body.update(
        {
            "policy_id": policy_id,
            "policy_version": 1,
            "previous_version": None,
            "domain_id": domain,
            "status": "draft",
            "created_by": principal_id("1"),
            "published_at": None,
            "published_intent_id": None,
            "published_audit_id": None,
        }
    )
    body.pop("content_sha256", None)
    return body


def observation(
    *, domain: str, policy_id: str, rule_id: str, rule_kind: str, evidence: list[dict[str, Any]]
) -> ViolationObservation:
    return ViolationObservation(
        cloud="commercial",
        customer_id=CUSTOMER,
        domain_id=domain,
        policy_id=policy_id,
        policy_version=1,
        rule_id=rule_id,
        rule_kind=rule_kind,  # pyright: ignore[reportArgumentType]
        severity="high",
        subject=TargetRef(canonical_id=SUBJECT, entity_type="agent"),
        evidence_class="test",
        evidence=tuple(PolicyViolationEvidence.model_validate(e) for e in evidence),
        run_id="run-" + uuid.uuid4().hex[:8],
        correlation_id="corr-test",
    )


def interaction(domain: str = D1, **overrides: Any) -> InteractionRecord:
    doc: dict[str, Any] = {
        "schema_version": "1.2.0",
        "interaction_id": str(uuid.uuid4()),
        "cloud": "commercial",
        "customer_id": CUSTOMER,
        "domain_id": domain,
        "source_id": "otel-gateway",
        "event_id": "evt-" + uuid.uuid4().hex[:8],
        "correlation_id": "corr-" + uuid.uuid4().hex[:8],
        "capture_source": "edge_push",
        "occurred_at": "2026-12-01T10:15:00Z",
        "captured_at": "2026-12-01T10:15:01Z",
        "agent_id": SUBJECT,
        "tool_id": None,
        "principal_id": principal_id("9"),
        "capture_policy_id": "support-capture",
        "capture_policy_version": 2,
        "detector_set_version": "detectors-1.0",
        "redaction_state": "redacted",
        "parts": [{"part": "prompt", "char_count": 40, "truncated": False}],
        "content_ref": {
            "pointer": "content/" + uuid.uuid4().hex,
            "kek_uri": "https://acme-kv.vault.azure.net/keys/ns-content-kek",
            "algorithm": "aes_256_gcm",
            "byte_length": 120,
            "ciphertext_sha256": hashlib.sha256(uuid.uuid4().bytes).hexdigest(),
        },
        "findings_summary": [{"category": "us_ssn", "count": 2, "action": "replaced"}],
        "sensitivity_categories": ["pii"],
        "data_asset_ids": [],
        "expires_at": "2027-02-18T10:15:01Z",
    }
    doc.update(overrides)
    return InteractionRecord.model_validate(doc)


class FakeInteractions:
    def __init__(self, records: list[InteractionRecord]) -> None:
        self.records = records
        self.calls: list[tuple[str, InteractionMetadataQuery]] = []

    async def search(
        self, scope: IdentityScope, domain_id: str, query: InteractionMetadataQuery
    ) -> list[InteractionRecord]:
        self.calls.append((domain_id, query))
        out = [r for r in self.records if r.domain_id.root == domain_id]
        if query.detected_category is not None:
            out = [
                r
                for r in out
                if any(f.category.root == query.detected_category for f in r.findings_summary or [])
            ]
        return out[: query.limit]


class FakeTrail:
    def __init__(self) -> None:
        self.calls: list[str] = []

    async def trail(self, scope: IdentityScope, violation: StoredViolation) -> GovernanceTrailView:
        self.calls.append(violation.violation.violation_id.root)
        steps = tuple(
            TrailStepView(
                step=name,
                status="present" if i < 5 else "missing",
                at="2026-12-01T10:00:00Z" if i < 5 else None,
                audit_ids=(str(uuid.uuid4()),) if i < 5 else (),
                refs=(violation.violation.violation_id.root,) if i == 4 else (),
            )
            for i, name in enumerate(
                (
                    "registered",
                    "approved",
                    "captured",
                    "classified",
                    "violation_opened",
                    "notified",
                    "fix_proposed",
                    "fix_approved",
                    "fix_verified",
                    "violation_resolved",
                )
            )
        )
        return GovernanceTrailView(
            violation_id=violation.violation.violation_id.root,
            domain_id=violation.violation.domain_id.root,
            steps=steps,
            complete=False,
            chain_verified=True,
            truncated=False,
        )


class FakeRequester:
    """PRP-105's exception service stand-in: rechecks action.propose like the real one."""

    def __init__(self) -> None:
        self.calls: list[tuple[Any, str | None, str]] = []

    async def request(
        self, scope: IdentityScope, request: Any, *, correlation_id: str, channel: Any = "rest"
    ) -> Any:
        self.calls.append((request, channel, correlation_id))
        exception = SimpleNamespace(
            exception_id=str(uuid.uuid4()),
            expires_at=request.expires_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
            requested_at="2026-12-01T12:00:00Z",
        )
        return SimpleNamespace(
            exception=SimpleNamespace(exception=exception, etag="e1"),
            review_item=SimpleNamespace(item_id="hitl-" + uuid.uuid4().hex[:8]),
        )


@dataclass
class FakeDrafter:
    requests: list[tuple[DraftRequest, str]] = field(default_factory=list[tuple[DraftRequest, str]])

    async def draft(self, scope: IdentityScope, request: DraftRequest, *, domain_id: str) -> Any:
        self.requests.append((request, domain_id))
        return SimpleNamespace(
            intent_id=str(uuid.uuid4()),
            state="drafted",
            action_kind=request.action_kind,
            created_at="2026-12-01T12:00:00Z",
        )


@dataclass
class World:
    policies: InMemoryPolicyDefinitionStore
    violations: InMemoryViolationStore
    bindings: InMemoryBindingStore
    requester: FakeRequester
    drafter: FakeDrafter
    interactions: FakeInteractions
    trail: FakeTrail
    pii_violation: str
    d2_violation: str
    binding_ids: dict[str, str]

    def ports(self, **overrides: Any) -> GovernanceToolPorts:
        values: dict[str, Any] = {
            "policies": self.policies,
            "violations": self.violations,
            "bindings": self.bindings,
            "exceptions": self.requester,
            "interactions": self.interactions,
            "trail": self.trail,
        }
        values.update(overrides)
        return GovernanceToolPorts(**values)

    def context(self, channel: str = "chat", **overrides: Any) -> GovernanceToolContext:
        return GovernanceToolContext(
            ports=self.ports(**overrides),
            channel=channel,  # pyright: ignore[reportArgumentType]
            correlation_id="corr-gov-test",
            drafter=self.drafter,
            clock=lambda: NOW,
        )

    def registry(self, channel: str = "chat", **overrides: Any) -> ToolRegistry:
        return ToolRegistry(governance_specs(self.context(channel, **overrides)))

    def copilot_registry(self, source: Any = None, **kwargs: Any) -> ToolRegistry:
        anything: Any = SimpleNamespace()
        return build_copilot_registry(
            CopilotToolDependencies(
                catalog=anything,
                metrics=anything,
                recommendations=anything,
                evidence=anything,
                drafter=self.drafter,
                clock=lambda: NOW,
                governance=source if source is not None else (lambda: self.ports()),
                correlation_id="corr-turn",
            ),
            **kwargs,
        )


async def build_world() -> World:
    policies = InMemoryPolicyDefinitionStore()
    stored = await policies.create_draft(policy_draft())
    await policies.create_draft(policy_draft("finance-governance", D2))
    violations = InMemoryViolationStore()
    pii = observation(
        domain=D1,
        policy_id="pii-governance",
        rule_id=stored.policy.rules[0].rule_id.root,
        rule_kind=stored.policy.rules[0].kind.root,
        evidence=[
            {
                "evidence_kind": "interaction_record",
                "ref": str(uuid.uuid4()),
                "observed_at": "2026-12-01T10:00:00Z",
            }
        ],
    )
    first = await violations.upsert_observed(dedup_key_of(pii), pii, now=NOW - timedelta(hours=1))
    other = observation(
        domain=D2,
        policy_id="finance-governance",
        rule_id="r-finance",
        rule_kind="residency",
        evidence=[
            {
                "evidence_kind": "catalog_entity",
                "ref": SUBJECT,
                "observed_at": "2026-12-01T10:00:00Z",
            }
        ],
    )
    second = await violations.upsert_observed(dedup_key_of(other), other, now=NOW)
    bindings = InMemoryBindingStore()
    made = await bindings.ensure_bindings(
        stored.policy, binding_points_for(stored.policy), "audit", updated_by=principal_id("1")
    )
    binding_ids = {b.binding.point.root: b.binding.binding_id.root for b in made}
    return World(
        policies=policies,
        violations=violations,
        bindings=bindings,
        requester=FakeRequester(),
        drafter=FakeDrafter(),
        interactions=FakeInteractions(
            [interaction(D1), interaction(D2), interaction(D1, findings_summary=[])]
        ),
        trail=FakeTrail(),
        pii_violation=first.stored.violation.violation_id.root,
        d2_violation=second.stored.violation.violation_id.root,
        binding_ids=binding_ids,
    )


def dedup_key_of(obs: ViolationObservation) -> str:
    return dedup_key(obs.policy_id, obs.rule_id, obs.subject.canonical_id, obs.evidence_class)
