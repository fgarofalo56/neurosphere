"""Harness for the PRP-131 route tests: the factory app (every registered router), the PRP-06
dev-issuer authz harness, the in-memory catalog and audit, and the safety service plus card
builder installed on ``app.state`` exactly as ``runtime/builders/cards.py`` installs them.
Synthetic ``contoso`` ids only; idempotency keys are generated at run time."""

from __future__ import annotations

import asyncio
import json
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from authz.authz_helpers import (  # pyright: ignore[reportMissingImports]
    FINANCE,
    OPERATIONS,
    policy,
    principal_id_for,
    role,
)
from neurosphere_api.cards import configure_cards
from neurosphere_api.evaluation.safety import catalog_subject_lookup, configure_safety_records
from neurosphere_contracts.evaluation.v1.evaluation_result import EvaluationResult
from neurosphere_core.auth.scope import Role
from neurosphere_core.cards import CardBuilder, CardSources
from neurosphere_core.evaluation.safety import InMemorySafetyEvaluationStore, SafetyRecordService
from neurosphere_core.evaluation.store import InMemoryEvaluationStore
from neurosphere_core.risk import RiskRegisterReader, in_memory_risk_stores
from neurosphere_core.scope import IdentityScope
from ui_adapters_api.adapter_support import (  # pyright: ignore[reportMissingImports]
    World,
    agent_doc,
    make_world,
)

BASE = "/api/v1/evaluation/safety"
CARDS = "/api/v1/cards"
STEWARD = "00000000-0000-4000-8000-0000000000b1"
STEWARD_2 = "00000000-0000-4000-8000-0000000000b2"
VIEWER = "00000000-0000-4000-8000-0000000000b3"
ANALYST = "00000000-0000-4000-8000-0000000000b4"
AUDITOR = "00000000-0000-4000-8000-0000000000b5"
OUTSIDER = "00000000-0000-4000-8000-0000000000b6"
NOBODY = "00000000-0000-4000-8000-0000000000b7"
EXPIRED = "00000000-0000-4000-8000-0000000000b8"
ADMIN = "00000000-0000-4000-8000-0000000000b9"

VERSION = "commercial:contoso:foundry:agent_version:support-bot/v3"
AGENT = "commercial:contoso:foundry:agent:support-bot"
DEPLOYMENT = "commercial:contoso:foundry:model_deployment:gpt-4o-prod"
OPS_VERSION = "commercial:contoso:foundry:agent_version:ops-bot/v1"
GHOST_VERSION = "commercial:contoso:foundry:agent_version:ghost/v9"
EVALUATION_ID = "eval:offline-42"
_ROOT = Path(__file__).resolve().parents[4]
EXAMPLES_DIR = _ROOT / "packages/contracts/schemas/catalog/v1/examples/valid"
_EVAL_EXAMPLE = _ROOT / "packages/contracts/schemas/evaluation/v1/examples/valid"


def key() -> str:
    return "key-" + uuid.uuid4().hex


def records(domain: str, subject: str) -> str:
    return f"{BASE}/domains/{domain}/subjects/{subject}/records"


def card_path(domain: str, kind: str, subject: str, *, export: bool = False) -> str:
    middle = "exports/" if export else ""
    return f"{CARDS}/domains/{domain}/{middle}{kind}/{subject}"


def body(**patch: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "idempotency_key": key(),
        "method": "red_team_automated",
        "performed_at": "2026-11-30T10:00:00Z",
        "attack_categories": ["jailbreak", "prompt-injection"],
        "tool_ref": "example-red-team-tool",
        "findings": {"critical": 0, "high": 2},
        "evidence_refs": ["https://reports.example.invalid/redteam/summary", "artifact-7f3a2b"],
    }
    base.update(patch)
    return base


def _doc(name: str, domain: str, **patch: Any) -> dict[str, Any]:
    text = (EXAMPLES_DIR / name).read_text(encoding="utf-8")
    raw = json.loads(text.replace("commercial:contoso:neurosphere:domain:finance", domain))
    raw.update(patch)
    return raw


@dataclass
class CardsWorld:
    world: World
    service: SafetyRecordService
    builder: CardBuilder
    evaluations: InMemoryEvaluationStore
    store: InMemorySafetyEvaluationStore

    @property
    def client(self) -> Any:
        return self.world.h.client

    def auth(self, who: str | None) -> dict[str, str]:
        return self.world.headers(who) if who else {}

    def get(self, who: str | None, path: str, **params: Any) -> Any:
        return self.client.get(path, headers=self.auth(who), params=params or None)

    def post(self, who: str | None, path: str, payload: Any = None) -> Any:
        return self.client.post(
            path, json=payload if payload is not None else {}, headers=self.auth(who)
        )

    def scope(self, who: str) -> IdentityScope:
        return asyncio.run(self.world.scope_of(who))

    def audit_text(self, chain: str = "contoso.finance") -> str:
        return json.dumps([r.model_dump(mode="json") for r in self.world.records(chain)])

    def kinds(self, chain: str = "contoso.finance") -> list[str]:
        return [str(r.kind) for r in self.world.records(chain)]

    def put_evaluation(self, **patch: Any) -> EvaluationResult:
        raw = json.loads(
            (_EVAL_EXAMPLE / "evaluation-result.offline-llm-judge.json").read_text(encoding="utf-8")
        )
        raw.update(domain_id=FINANCE, subject_id=VERSION, customer_id="contoso")
        raw["judge"]["judge_model_id"] = DEPLOYMENT
        raw.update(patch)
        result = EvaluationResult.model_validate(raw)
        asyncio.run(self.evaluations.put_result(result))
        return result


def build() -> CardsWorld:
    world = make_world()
    h = world.h
    for p in (
        policy(STEWARD, role(Role.DOMAIN_STEWARD, FINANCE)),
        policy(STEWARD_2, role(Role.DOMAIN_STEWARD, FINANCE)),
        policy(VIEWER, role(Role.VIEWER, FINANCE)),
        policy(ANALYST, role(Role.ANALYST, FINANCE)),
        policy(AUDITOR, role(Role.SECURITY_AUDITOR, FINANCE)),
        policy(OUTSIDER, role(Role.DOMAIN_STEWARD, OPERATIONS)),
        policy(NOBODY),
        policy(EXPIRED, role(Role.DOMAIN_STEWARD, FINANCE, expires_in=1)),
        policy(ADMIN, role(Role.ADMIN, FINANCE)),
    ):
        h.repo.put_principal(p)
    world.seed(
        agent_doc("support-bot", FINANCE, current_version_id=VERSION),
        _doc("agent_version.approved.json", FINANCE),
        _doc("model_deployment.minimal-and-typical.json", FINANCE),
        _doc("agent_version.approved.json", OPERATIONS, id=OPS_VERSION),
    )

    def now() -> datetime:
        return datetime.fromtimestamp(h.clock.now, UTC)

    store = InMemorySafetyEvaluationStore()
    evaluations = InMemoryEvaluationStore()
    service = SafetyRecordService(
        store, world.audit, catalog_subject_lookup(world.repo), evaluations, clock=now
    )
    sources = CardSources(
        catalog=world.repo,
        evaluations=evaluations,
        safety=service.reader,
        risk=RiskRegisterReader(in_memory_risk_stores(), clock=now),
        clock=now,
    )
    builder = CardBuilder(sources)
    configure_safety_records(h.app, service, None)
    configure_cards(h.app, builder, None)
    return CardsWorld(world, service, builder, evaluations, store)


__all__ = [
    "ADMIN",
    "AGENT",
    "ANALYST",
    "AUDITOR",
    "DEPLOYMENT",
    "EVALUATION_ID",
    "EXPIRED",
    "FINANCE",
    "GHOST_VERSION",
    "NOBODY",
    "OPERATIONS",
    "OPS_VERSION",
    "OUTSIDER",
    "STEWARD",
    "STEWARD_2",
    "VERSION",
    "VIEWER",
    "CardsWorld",
    "body",
    "build",
    "card_path",
    "key",
    "principal_id_for",
    "records",
]
