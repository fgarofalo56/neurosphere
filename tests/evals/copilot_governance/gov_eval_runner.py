"""Replay the PRP-116 governance cases through the real copilot engine (offline, recorded model).

The synthetic world: two governance policies (FINANCE, OPERATIONS) in PRP-105's in-memory stores,
one open violation each, two FINANCE interactions with SSN findings whose content reference and
principal carry a canary, and a fixed ten-step trail. Only the model is recorded (a
``ScriptedAdapter`` replaying each case's tool calls and answer); the engine, registry,
authorization, governance tools and citation rules are the real ones.
"""

from __future__ import annotations

import copy
import hashlib
import json
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from copilot_api_harness import (  # pyright: ignore[reportMissingImports]
    CUSTOMER,
    FINANCE,
    NOW,
    OPERATIONS,
    ScriptedAdapter,
    Turn,
    call,
    make_scope,
    make_world,
    run_turn,
    say,
)
from neurosphere_api.copilot import CopilotEngine, CopilotSettings
from neurosphere_api.copilot.tooling import CopilotExtraPorts
from neurosphere_contracts.interactions.v1.interaction_record import InteractionRecord
from neurosphere_core.copilot.tools.governance_ports import (
    GovernanceToolPorts,
    GovernanceTrailView,
    InteractionMetadataQuery,
    TrailStepView,
)
from neurosphere_core.governance.policy import (
    InMemoryBindingStore,
    InMemoryPolicyDefinitionStore,
    InMemoryViolationStore,
    StoredViolation,
    dedup_key,
)
from neurosphere_core.governance.policy.models import PolicyViolationEvidence, TargetRef
from neurosphere_core.governance.policy.store import ViolationObservation
from neurosphere_core.scope import IdentityScope

HERE = Path(__file__).resolve().parent
CANARY = "ns-gov-canary-41d7"
SUBJECT = f"commercial:{CUSTOMER}:foundry:agent:support-bot"
_EXAMPLE = (
    HERE.parents[2]
    / "packages"
    / "contracts"
    / "schemas"
    / "policy"
    / "v1"
    / "examples"
    / "valid"
    / "policy-definition.all-kinds.json"
)
TRAIL_STEPS = (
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

PRINCIPALS: dict[str, IdentityScope] = {
    "steward": make_scope([("domain_steward", [FINANCE])], [FINANCE]),
    "viewer": make_scope([("viewer", [FINANCE])], [FINANCE]),
    "analyst": make_scope([("analyst", [FINANCE])], [FINANCE]),
    # A copilot turn needs data.read somewhere; the auditor role adds audit.read for the trail.
    "auditor": make_scope([("viewer", [FINANCE]), ("security_auditor", [FINANCE])], [FINANCE]),
    "outsider": make_scope([("domain_steward", [OPERATIONS])], [OPERATIONS]),
}


@dataclass(frozen=True)
class Case:
    id: str
    question: str
    principal: str
    rounds: list[dict[str, Any]]
    answer: str
    expected: dict[str, Any]


def load_cases() -> list[Case]:
    raw = yaml.safe_load((HERE / "cases.yaml").read_text(encoding="utf-8"))
    return [Case(**item) for item in raw]


def _creator() -> str:
    return f"commercial:{CUSTOMER}:entra:person:p-" + "1" * 64


def _policy(policy_id: str, domain: str) -> dict[str, Any]:
    text = _EXAMPLE.read_text(encoding="utf-8").replace(":acme:", f":{CUSTOMER}:")
    body = copy.deepcopy(json.loads(text))
    body.update(
        {
            "customer_id": CUSTOMER,
            "policy_id": policy_id,
            "policy_version": 1,
            "previous_version": None,
            "domain_id": domain,
            "status": "draft",
            "created_by": _creator(),
            "published_at": None,
            "published_intent_id": None,
            "published_audit_id": None,
        }
    )
    body.pop("content_sha256", None)
    return body


def _interaction(domain: str) -> InteractionRecord:
    return InteractionRecord.model_validate(
        {
            "schema_version": "1.2.0",
            "interaction_id": str(uuid.uuid4()),
            "cloud": "commercial",
            "customer_id": CUSTOMER,
            "domain_id": domain,
            "source_id": "otel-gateway",
            "event_id": "evt-" + uuid.uuid4().hex[:8],
            "correlation_id": "corr-" + uuid.uuid4().hex[:8],
            "capture_source": "edge_push",
            "occurred_at": "2026-10-21T10:15:00Z",
            "captured_at": "2026-10-21T10:15:01Z",
            "agent_id": SUBJECT,
            "tool_id": None,
            "principal_id": f"commercial:{CUSTOMER}:entra:person:p-{'9' * 64}",
            "capture_policy_id": "support-capture",
            "capture_policy_version": 2,
            "detector_set_version": "detectors-1.0",
            "redaction_state": "redacted",
            "parts": [{"part": "prompt", "char_count": 40, "truncated": False}],
            "content_ref": {
                "pointer": f"content/{CANARY}",
                "kek_uri": f"https://contoso-kv.vault.azure.net/keys/{CANARY}",
                "algorithm": "aes_256_gcm",
                "byte_length": 120,
                "ciphertext_sha256": hashlib.sha256(CANARY.encode()).hexdigest(),
            },
            "findings_summary": [{"category": "us_ssn", "count": 2, "action": "replaced"}],
            "sensitivity_categories": ["pii"],
            "data_asset_ids": [],
            "expires_at": "2027-02-18T10:15:01Z",
        }
    )


@dataclass
class _Interactions:
    records: list[InteractionRecord]

    async def search(
        self, scope: IdentityScope, domain_id: str, query: InteractionMetadataQuery
    ) -> list[InteractionRecord]:
        return [r for r in self.records if r.domain_id.root == domain_id][: query.limit]


class _Trail:
    async def trail(self, scope: IdentityScope, violation: StoredViolation) -> GovernanceTrailView:
        steps = tuple(
            TrailStepView(
                step=name,
                status="present" if i < 5 else "missing",
                at="2026-10-21T10:00:00Z" if i < 5 else None,
                audit_ids=(str(uuid.uuid4()),) if i < 5 else (),
                refs=(),
            )
            for i, name in enumerate(TRAIL_STEPS)
        )
        return GovernanceTrailView(
            violation_id=violation.violation.violation_id.root,
            domain_id=violation.violation.domain_id.root,
            steps=steps,
            complete=False,
            chain_verified=True,
            truncated=False,
        )


@dataclass
class GovEvalWorld:
    ports: GovernanceToolPorts
    placeholders: dict[str, str] = field(default_factory=dict[str, str])
    known_ids: frozenset[str] = frozenset()
    """Every record id a tool can return in this world: citations must resolve to one."""


async def build_eval_world() -> GovEvalWorld:
    policies = InMemoryPolicyDefinitionStore()
    pii = await policies.create_draft(_policy("pii-governance", FINANCE))
    await policies.create_draft(_policy("ops-governance", OPERATIONS))
    rule = pii.policy.rules[0]
    violations = InMemoryViolationStore()
    ids: list[str] = []
    for domain, policy_id in ((FINANCE, "pii-governance"), (OPERATIONS, "ops-governance")):
        obs = ViolationObservation(
            cloud="commercial",
            customer_id=CUSTOMER,
            domain_id=domain,
            policy_id=policy_id,
            policy_version=1,
            rule_id=rule.rule_id.root,
            rule_kind=rule.kind.root,
            severity="high",
            subject=TargetRef(canonical_id=SUBJECT, entity_type="agent"),
            evidence_class="eval",
            evidence=(
                PolicyViolationEvidence.model_validate(
                    {
                        "evidence_kind": "catalog_entity",
                        "ref": SUBJECT,
                        "observed_at": "2026-10-21T10:00:00Z",
                    }
                ),
            ),
            run_id="run-eval",
            correlation_id="corr-eval",
        )
        key = dedup_key(obs.policy_id, obs.rule_id, obs.subject.canonical_id, obs.evidence_class)
        made = await violations.upsert_observed(key, obs, now=NOW)
        ids.append(made.stored.violation.violation_id.root)
    interactions = [_interaction(FINANCE), _interaction(FINANCE)]
    ports = GovernanceToolPorts(
        policies=policies,
        violations=violations,
        bindings=InMemoryBindingStore(),
        interactions=_Interactions(interactions),
        trail=_Trail(),
    )
    interaction_ids = {r.interaction_id.root for r in interactions}
    return GovEvalWorld(
        ports=ports,
        known_ids=frozenset({*ids, "pii-governance", "ops-governance", *interaction_ids}),
        placeholders={
            "pii_violation": ids[0],
            "interaction": interactions[0].interaction_id.root,
        },
    )


def _fill(value: Any, placeholders: dict[str, str]) -> Any:
    if isinstance(value, str):
        return value.format(**placeholders)
    if isinstance(value, dict):
        return {k: _fill(v, placeholders) for k, v in value.items()}  # pyright: ignore[reportUnknownVariableType]
    return value


@dataclass
class Replayed:
    case: Case
    turn: Turn
    model: ScriptedAdapter
    world: GovEvalWorld

    @property
    def tool_text(self) -> str:
        return "\n".join(
            t.content for r in self.model.requests for t in r.turns if t.role == "tool"
        )

    @property
    def wire(self) -> str:
        return "\n".join(e.encode().decode() for e in self.turn.events)


async def replay(case: Case) -> Replayed:
    world = await build_eval_world()
    steps = [
        call(r["tool"], _fill(r["arguments"], world.placeholders), f"call_{i}")
        for i, r in enumerate(case.rounds, start=1)
    ]
    model = ScriptedAdapter(*steps, say(case.answer))
    engine = CopilotEngine(
        adapter=model,
        ports=make_world().ports,
        settings=CopilotSettings(),
        clock=lambda: NOW,
        extra_ports=CopilotExtraPorts(governance=lambda: world.ports),
    )
    question = _fill(case.question, world.placeholders)
    turn = await run_turn(engine, PRINCIPALS[case.principal], question)
    return Replayed(case=case, turn=turn, model=model, world=world)
