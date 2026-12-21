"""Shared world for the PRP-131 card tests: an in-memory catalog, evaluations, risk, safety.

Synthetic ``acme`` ids only. Catalog documents come from the PRP-99 contract examples with the
customer and domain rewritten, so they stay valid against the generated models.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from neurosphere_contracts.evaluation.v1.evaluation_result import EvaluationResult
from neurosphere_contracts.risk.v1.ai_system import AiSystem
from neurosphere_contracts.risk.v1.risk_tier import RiskTierDetermination
from neurosphere_contracts.scope.v1.identity_scope import IdentityScope as ContractScope
from neurosphere_core.cards import CardBuilder, CardSources
from neurosphere_core.catalog.repo import InMemoryCatalogRepository
from neurosphere_core.catalog.repo.documents import parse_edge, parse_entity
from neurosphere_core.evaluation.safety import (
    InMemorySafetyEvaluationStore,
    SafetyEvaluationReader,
    validate_record,
)
from neurosphere_core.evaluation.store import InMemoryEvaluationStore
from neurosphere_core.paging import Page
from neurosphere_core.risk import RiskRegisterReader, in_memory_risk_stores
from neurosphere_core.risk.store import RiskStores
from neurosphere_core.scope import IdentityScope

CUSTOMER = "acme"
NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
ROOT = Path(__file__).resolve().parents[4]
EXAMPLES = ROOT / "packages/contracts/schemas/catalog/v1/examples/valid"
EVAL_EXAMPLE = (
    ROOT
    / "packages/contracts/schemas/evaluation/v1/examples/valid"
    / "evaluation-result.offline-llm-judge.json"
)
DOMAIN_A = "commercial:acme:catalog:domain:a"
DOMAIN_B = "commercial:acme:catalog:domain:b"
AGENT = "commercial:acme:foundry:agent:support-bot"
VERSION = "commercial:acme:foundry:agent_version:support-bot/v3"
DEPLOYMENT = "commercial:acme:foundry:model_deployment:gpt-4o-prod"
TOOL = "commercial:acme:foundry:tool:server=crm/tool=lookup"
SOURCE = "commercial:acme:foundry:grounding_source:index/hr-policies"
OWNER = "commercial:acme:foundry:owner:team-payments"
HIDDEN_TOOL = "commercial:acme:foundry:tool:server=secret/tool=hidden"
OTHER_VERSION = "commercial:acme:foundry:agent_version:payroll-bot/v1"


def principal_id(hex_char: str) -> str:
    return f"commercial:{CUSTOMER}:entra:person:p-{hex_char * 64}"


def make_scope(
    hex_char: str, roles: Sequence[tuple[str, Sequence[str]]], *, expires: str | None = None
) -> IdentityScope:
    allowed = sorted({d for _, ds in roles for d in ds})
    payload: dict[str, Any] = {
        "schema_version": "1.0.0",
        "cloud": "commercial",
        "customer_id": CUSTOMER,
        "principal": {
            "principal_id": principal_id(hex_char),
            "principal_pseudonym": f"p-{hex_char * 64}",
            "principal_kind": "user",
        },
        "roles": [
            {
                "role": role,
                "domain_ids": list(domains),
                **({"expires_at": expires} if expires else {}),
            }
            for role, domains in roles
        ],
        "allowed_domains": allowed,
        "allowed_resources": [],
        "policy_version": "v1",
        "derived_at": "2026-01-01T00:00:00Z",
        "scope_hash": "sha256:" + hashlib.sha256(hex_char.encode()).hexdigest(),
    }
    return IdentityScope._from_verified_contract(ContractScope.model_validate(payload))


ADMIN_ALL = make_scope("a", [("admin", [DOMAIN_A, DOMAIN_B])], expires="2027-01-01T00:00:00Z")
STEWARD = make_scope("b", [("domain_steward", [DOMAIN_A, DOMAIN_B])])
VIEWER = make_scope("d", [("viewer", [DOMAIN_A])])
OUTSIDER = make_scope("e", [("domain_steward", [DOMAIN_B])])
# data.read and risk.read but no govpolicy.read: an analyst has govpolicy.read via viewer, so use
# a custom pair: viewer in A plus nothing else cannot drop it; the policy-limited reader below
# is built by a permission check instead.


def _rewrite(text: str) -> str:
    return text.replace("commercial:contoso:neurosphere:domain:finance", DOMAIN_A).replace(
        "contoso", CUSTOMER
    )


def doc(name: str, **patch: Any) -> dict[str, Any]:
    raw = json.loads(_rewrite((EXAMPLES / name).read_text(encoding="utf-8")))
    raw.update(patch)
    return raw


def edge_doc(example: str, edge_id: str, source: str, target: str, **patch: Any) -> dict[str, Any]:
    raw = doc(example)
    raw.update(id=edge_id, source_id=source, target_id=target, version=1, etag="caller-etag")
    raw.update(patch)
    return raw


def evaluation_result(**patch: Any) -> EvaluationResult:
    raw = json.loads(EVAL_EXAMPLE.read_text(encoding="utf-8"))
    raw.update(customer_id=CUSTOMER, domain_id=DOMAIN_A, subject_id=VERSION, cloud="commercial")
    raw["judge"]["judge_model_id"] = DEPLOYMENT
    raw.update(patch)
    return EvaluationResult.model_validate(raw)


@dataclass
class FakeViolations:
    """Counts open violations per (domain, subject); records the filters it was asked for."""

    count: int = 0
    more: bool = False
    calls: list[Any] = field(default_factory=list)

    async def list(self, customer_id: str, filters: Any, page: Any) -> Page[Any]:
        self.calls.append((customer_id, filters, page))
        items = tuple(object() for _ in range(self.count))
        return Page[Any](items=items, next_cursor="more" if self.more else None)


@dataclass
class CardWorld:
    catalog: InMemoryCatalogRepository
    evaluations: InMemoryEvaluationStore
    safety_store: InMemorySafetyEvaluationStore
    risk_stores: RiskStores
    violations: FakeViolations
    builder: CardBuilder
    sources: CardSources
    denied: set[str] = field(default_factory=set)


async def _seed(catalog: InMemoryCatalogRepository, *, hidden: bool = True) -> None:
    async def run() -> None:
        for body in (
            doc("agent.minimal-and-typical.json", attributes=None, external_agent_id=None),
            doc("agent_version.approved.json"),
            doc("model_deployment.minimal-and-typical.json"),
            doc("tool.minimal-and-typical.json"),
            doc("grounding_source.minimal-and-typical.json"),
            doc("owner.minimal-and-typical.json"),
            doc("tool.minimal-and-typical.json", id=HIDDEN_TOOL, domain_id=DOMAIN_B),
        ):
            await catalog.create_entity(STEWARD, parse_entity(body))
        for edge in (
            edge_doc(
                "owned_by.asserted.json", "commercial:acme:neurosphere:owned_by:e1", AGENT, OWNER
            ),
            edge_doc(
                "uses_model.asserted.json",
                "commercial:acme:neurosphere:uses_model:e1",
                VERSION,
                DEPLOYMENT,
            ),
            edge_doc(
                "invokes.asserted.json", "commercial:acme:neurosphere:invokes:e1", VERSION, TOOL
            ),
            *(
                [
                    edge_doc(
                        "invokes.asserted.json",
                        "commercial:acme:neurosphere:invokes:e2",
                        VERSION,
                        HIDDEN_TOOL,
                    )
                ]
                if hidden
                else []
            ),
            edge_doc(
                "reads.asserted.json", "commercial:acme:neurosphere:reads:e1", VERSION, SOURCE
            ),
        ):
            await catalog.put_edge(STEWARD, parse_edge(edge), None)

    await run()


async def build_world(
    *, with_risk: bool = True, with_safety: bool = True, hidden: bool = True
) -> CardWorld:
    catalog = InMemoryCatalogRepository()
    await _seed(catalog, hidden=hidden)
    evaluations = InMemoryEvaluationStore()
    safety_store = InMemorySafetyEvaluationStore()
    risk_stores = in_memory_risk_stores()
    violations = FakeViolations()
    world_denied: set[str] = set()

    def check(scope: IdentityScope, permission: Any, domain: str, now: datetime) -> bool:
        from neurosphere_core.auth.scope.permissions import permits

        if str(permission.value) in world_denied:
            return False
        return permits(scope, permission, now=now, domain_id=domain)

    def clock() -> datetime:
        return NOW

    sources = CardSources(
        catalog=catalog,
        evaluations=evaluations,
        safety=SafetyEvaluationReader(safety_store, permission_check=check, clock=clock)
        if with_safety
        else None,
        violations=violations,  # type: ignore[arg-type]
        risk=RiskRegisterReader(risk_stores, permission_check=check, clock=clock)
        if with_risk
        else None,
        permission_check=check,
        clock=clock,
    )
    return CardWorld(
        catalog,
        evaluations,
        safety_store,
        risk_stores,
        violations,
        CardBuilder(sources),
        sources,
        world_denied,
    )


async def add_risk(
    world: CardWorld, *, tier: str = "high", intended_use: str = "Triage claims."
) -> None:
    system = AiSystem.model_validate(
        {
            "schema_version": "1.0.0",
            "ai_system_id": "claims",
            "version": 1,
            "cloud": "commercial",
            "customer_id": CUSTOMER,
            "domain_id": DOMAIN_A,
            "display_name": "Claims triage",
            "member_ids": [VERSION, DEPLOYMENT],
            "owner_ids": [],
            "intended_use": intended_use,
            "state": "registered",
            "current_determination_id": "det-1",
            "created_at": "2026-11-01T00:00:00Z",
            "updated_at": "2026-11-01T00:00:00Z",
        }
    )
    await world.risk_stores.systems.create(system)
    await world.risk_stores.determinations.create(
        RiskTierDetermination.model_validate(
            {
                "schema_version": "1.0.0",
                "determination_id": "det-1",
                "ai_system_id": "claims",
                "framework": "internal",
                "tier": tier,
                "questionnaire_id": "ai-use-v1",
                "questionnaire_version": "1",
                "answers": [{"question_id": "q1", "answer": "unknown", "note": ""}],
                "determined_by": principal_id("b"),
                "determined_at": "2026-11-02T00:00:00Z",
                "review_item_id": None,
                "cloud": "commercial",
                "customer_id": CUSTOMER,
                "domain_id": DOMAIN_A,
            }
        )
    )


async def add_safety(world: CardWorld, **patch: Any) -> Any:
    body: dict[str, Any] = {
        "schema_version": "1.0.0",
        "record_id": "sr-"
        + hashlib.sha256(json.dumps(patch, sort_keys=True).encode()).hexdigest()[:48],
        "cloud": "commercial",
        "customer_id": CUSTOMER,
        "domain_id": DOMAIN_A,
        "subject_id": VERSION,
        "method": "red_team_automated",
        "origin": "imported",
        "tool_ref": "example-tool",
        "attack_categories": ["jailbreak"],
        "performed_at": "2026-11-20T10:00:00Z",
        "performed_by": None,
        "findings_by_severity": {
            "critical": 0,
            "high": 2,
            "medium": None,
            "low": None,
            "info": None,
        },
        "passed": None,
        "evidence_refs": ["artifact-1"],
        "imported_artifact_sha256": None,
        "dataset": None,
        "recorded_by": principal_id("b"),
        "recorded_at": "2026-11-21T00:00:00Z",
    }
    body.update(patch)
    record = validate_record(body)
    await world.safety_store.put(record, request_digest="d")
    return record
