"""Shared world for the PRP-131 core tests: scopes, a scope-filtered subject lookup, audit.

Synthetic ids only (customer ``acme``). Idempotency keys are generated at run time (secret scanners
flag key-shaped literals), never written as literals.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from neurosphere_contracts.evaluation.v1.evaluation_result import EvaluationResult
from neurosphere_contracts.scope.v1.identity_scope import IdentityScope as ContractScope
from neurosphere_core.audit import AuditRepository, InMemoryAuditStore
from neurosphere_core.evaluation.safety import (
    InMemorySafetyEvaluationStore,
    SafetyRecordRequest,
    SafetyRecordService,
    SubjectInfo,
)
from neurosphere_core.scope import IdentityScope

CUSTOMER = "acme"
NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
ROOT = Path(__file__).resolve().parents[4]
EVAL_EXAMPLE = (
    ROOT
    / "packages/contracts/schemas/evaluation/v1/examples/valid"
    / "evaluation-result.offline-llm-judge.json"
)


def dom(name: str) -> str:
    return f"commercial:{CUSTOMER}:catalog:domain:{name}"


DOMAIN_A = dom("a")
DOMAIN_B = dom("b")
VERSION_A = f"commercial:{CUSTOMER}:foundry:agent_version:triage-bot/v2"
DEPLOY_A = f"commercial:{CUSTOMER}:foundry:model_deployment:gpt-small"
AGENT_A = f"commercial:{CUSTOMER}:foundry:agent:triage-bot"
VERSION_B = f"commercial:{CUSTOMER}:foundry:agent_version:payroll-bot/v1"
TOOL_A = f"commercial:{CUSTOMER}:foundry:tool:search-tool"

CATALOG: dict[str, tuple[str, str]] = {
    VERSION_A: ("agent_version", DOMAIN_A),
    DEPLOY_A: ("model_deployment", DOMAIN_A),
    AGENT_A: ("agent", DOMAIN_A),
    VERSION_B: ("agent_version", DOMAIN_B),
    TOOL_A: ("tool", DOMAIN_A),
}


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


STEWARD = make_scope("b", [("domain_steward", [DOMAIN_A, DOMAIN_B])])
STEWARD_2 = make_scope("c", [("domain_steward", [DOMAIN_A])])
VIEWER = make_scope("d", [("viewer", [DOMAIN_A])])
ANALYST = make_scope("g", [("analyst", [DOMAIN_A])])
OUTSIDER = make_scope("e", [("domain_steward", [DOMAIN_B])])
EXPIRED = make_scope("f", [("domain_steward", [DOMAIN_A])], expires="2026-11-01T00:00:00Z")
AUDITOR = make_scope("h", [("security_auditor", [DOMAIN_A])], expires="2027-01-01T00:00:00Z")


def fresh_key() -> str:
    return "key-" + uuid.uuid4().hex


def clock() -> datetime:
    return NOW


def request(**patch: Any) -> SafetyRecordRequest:
    base: dict[str, Any] = {
        "idempotency_key": fresh_key(),
        "method": "red_team_automated",
        "performed_at": "2026-11-30T10:00:00Z",
        "attack_categories": ("jailbreak", "prompt-injection"),
        "tool_ref": "example-red-team-tool",
        "findings": {"critical": 0, "high": 2, "medium": None},
        "evidence_refs": ("https://reports.example.invalid/redteam/summary", "artifact-7f3a2b"),
    }
    base.update(patch)
    return SafetyRecordRequest(**base)


def evaluation_result(**patch: Any) -> EvaluationResult:
    raw = json.loads(EVAL_EXAMPLE.read_text(encoding="utf-8"))
    raw.update(
        customer_id=CUSTOMER,
        domain_id=DOMAIN_A,
        subject_id=VERSION_A,
        cloud="commercial",
    )
    raw["judge"]["judge_model_id"] = DEPLOY_A
    raw.update(patch)
    return EvaluationResult.model_validate(raw)


@dataclass
class FakeEvaluations:
    """Scope-filtered result source: a result is visible only in a domain of the caller."""

    results: dict[str, EvaluationResult] = field(default_factory=dict)

    async def get_result(
        self, scope: IdentityScope, domain: str, evaluation_id: str
    ) -> EvaluationResult | None:
        found = self.results.get(evaluation_id)
        if found is None or domain not in scope.allowed_domains or found.domain_id.root != domain:
            return None
        return found


@dataclass
class World:
    service: SafetyRecordService
    store: InMemorySafetyEvaluationStore
    audit: AuditRepository
    audit_store: InMemoryAuditStore
    evaluations: FakeEvaluations
    lookups: list[tuple[str, str]]

    def audit_records(self) -> list[dict[str, Any]]:
        docs: dict[tuple[str, str], str] = self.audit_store._docs
        return [r for r in (json.loads(raw) for raw in docs.values()) if "kind" in r]

    def audit_text(self) -> str:
        return json.dumps(self.audit_records(), sort_keys=True)


class _AuditClock:
    def __init__(self) -> None:
        self._now = NOW

    def __call__(self) -> datetime:
        self._now += timedelta(milliseconds=1)
        return self._now


def build_world() -> World:
    audit_store = InMemoryAuditStore()
    audit = AuditRepository(audit_store, clock=_AuditClock())
    store = InMemorySafetyEvaluationStore()
    evaluations = FakeEvaluations()
    lookups: list[tuple[str, str]] = []

    async def subjects(scope: IdentityScope, entity_id: str) -> SubjectInfo | None:
        lookups.append((scope.to_contract().principal.principal_pseudonym, entity_id))
        found = CATALOG.get(entity_id)
        if found is None or found[1] not in scope.allowed_domains:
            return None
        return SubjectInfo(entity_type=found[0], domain_id=found[1])

    service = SafetyRecordService(store, audit, subjects, evaluations, clock=clock)
    return World(service, store, audit, audit_store, evaluations, lookups)
