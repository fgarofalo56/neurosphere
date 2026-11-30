"""Synthetic fixtures for the platform-control handler tests (in-memory stores, no I/O)."""

from __future__ import annotations

import copy
import hashlib
import itertools
import json
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from neurosphere_contracts.actions.v1.action_intent import ProposedDiff
from neurosphere_contracts.actions.v1.target_ref import TargetRef
from neurosphere_contracts.catalog.v1.agent_version import AgentVersion
from neurosphere_contracts.scope.v1.identity_scope import IdentityScope as ContractScope
from neurosphere_core.actions.platform_control import (
    PlatformControlContext,
    PlatformControlRequest,
)
from neurosphere_core.audit import AuditRepository, InMemoryAuditStore
from neurosphere_core.catalog.repo import InMemoryCatalogRepository
from neurosphere_core.governance.policy import (
    InMemoryBindingStore,
    InMemoryPolicyDefinitionStore,
    PolicyLifecycle,
)
from neurosphere_core.governance.policy.models import PolicyDefinition
from neurosphere_core.governance.policy.rules import (
    RuleContext,
    RuleEvaluatorRegistry,
    RuleOutcome,
)
from neurosphere_core.governance.policy.validation import validate_draft
from neurosphere_core.scope import IdentityScope

CUSTOMER = "acme"
NOW = datetime(2026, 11, 25, 12, 0, tzinfo=UTC)
_SCHEMAS = Path(__file__).resolve().parents[3] / "contracts" / "schemas"
_ids = itertools.count(1)


def synthetic_id() -> str:
    """A lowercase UUID that is obviously synthetic (counter in the low bits)."""
    return str(uuid.UUID(int=next(_ids)))


def dom(name: str, cloud: str = "commercial") -> str:
    return f"{cloud}:{CUSTOMER}:neurosphere:domain:{name}"


DOMAIN = dom("support")
OTHER_DOMAIN = dom("finance")


def person(char: str, cloud: str = "commercial") -> str:
    return f"{cloud}:{CUSTOMER}:entra:person:p-{char * 64}"


def make_scope(
    domains: Sequence[str] = (DOMAIN,), *, cloud: str = "commercial", char: str = "a"
) -> IdentityScope:
    payload: dict[str, Any] = {
        "schema_version": "1.0.0",
        "cloud": cloud,
        "customer_id": CUSTOMER,
        "principal": {
            "principal_id": person(char, cloud),
            "principal_pseudonym": f"p-{char * 64}",
            "principal_kind": "managed_identity",
        },
        "roles": [{"role": "domain_steward", "domain_ids": list(domains)}],
        "allowed_domains": list(domains),
        "allowed_resources": [],
        "policy_version": "v1",
        "derived_at": "2026-01-01T00:00:00Z",
        "scope_hash": "sha256:" + hashlib.sha256(f"{cloud}{char}".encode()).hexdigest(),
    }
    return IdentityScope._from_verified_contract(ContractScope.model_validate(payload))


class Clock:
    """Strictly increasing wall clock (audit chains need ordered timestamps)."""

    def __init__(self, start: datetime = NOW) -> None:
        self.now = start

    def __call__(self) -> datetime:
        self.now += timedelta(seconds=1)
        return self.now


def audit_repo() -> AuditRepository:
    return AuditRepository(InMemoryAuditStore(), clock=Clock())


def ctx(
    scope: IdentityScope,
    *,
    intent_id: str | None = None,
    audit_id: str | None = None,
    decided_by: str | None = None,
    with_ids: bool = True,
) -> PlatformControlContext:
    return PlatformControlContext(
        scope=scope,
        correlation_id="corr-pc-test",
        intent_id=intent_id or (synthetic_id() if with_ids else None),
        audit_id=audit_id or (synthetic_id() if with_ids else None),
        decided_by=decided_by,
    )


def request(
    kind: str, target: TargetRef, version: str, diff: ProposedDiff
) -> PlatformControlRequest:
    return PlatformControlRequest(
        action_kind=kind, target=target, target_version=version, proposed_diff=diff
    )


def wire_diff(operations: list[dict[str, Any]]) -> ProposedDiff:
    return ProposedDiff.model_validate({"format": "json_patch", "operations": operations})


def all_text(value: object) -> str:
    return json.dumps(value, default=str, sort_keys=True)


# --- governance policies --------------------------------------------------------------------


PII_RULE: dict[str, Any] = {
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


def policy_draft(
    policy_id: str = "pii-guard",
    *,
    cloud: str = "commercial",
    domain: str = DOMAIN,
    rules: Sequence[dict[str, Any]] | None = None,
    all_kinds: bool = False,
    version: int = 1,
) -> dict[str, Any]:
    path = _SCHEMAS / "policy" / "v1" / "examples" / "valid" / "policy-definition.all-kinds.json"
    body = json.loads(path.read_text(encoding="utf-8"))
    body.update(
        {
            "policy_id": policy_id,
            "policy_version": version,
            "previous_version": version - 1 if version > 1 else None,
            "cloud": cloud,
            "customer_id": CUSTOMER,
            "domain_id": domain,
            "status": "draft",
            "mode": "audit",
            "created_by": person("b", cloud),
            "published_at": None,
            "published_intent_id": None,
            "published_audit_id": None,
            "display_name": "No unapproved agent reads PII",
        }
    )
    body.pop("content_sha256", None)
    if not all_kinds:
        body["rules"] = [copy.deepcopy(r) for r in (rules or [PII_RULE])]
    return body


class CannedEvaluator:
    """A rule evaluator that finds nothing (publish only needs the kind to be available)."""

    def __init__(self, kind: str) -> None:
        self._kind = kind

    @property
    def kind(self) -> str:
        return self._kind

    async def evaluate(self, ctx: RuleContext, policy: Any, rule: Any) -> RuleOutcome:
        return RuleOutcome(kind=self._kind)


@dataclass
class PolicyWorld:
    policies: InMemoryPolicyDefinitionStore
    bindings: InMemoryBindingStore
    catalog: InMemoryCatalogRepository
    audit: AuditRepository
    lifecycle: PolicyLifecycle
    clock: Clock


def policy_world(cloud: str = "commercial") -> PolicyWorld:
    policies = InMemoryPolicyDefinitionStore()
    bindings = InMemoryBindingStore(cloud=cloud)  # type: ignore[arg-type]
    catalog = InMemoryCatalogRepository()
    audit = audit_repo()
    registry = RuleEvaluatorRegistry()
    registry.register(CannedEvaluator("data_sensitivity_access"))  # type: ignore[arg-type]
    clock = Clock()
    lifecycle = PolicyLifecycle(policies, bindings, audit, registry, catalog, clock=clock)
    return PolicyWorld(policies, bindings, catalog, audit, lifecycle, clock)


def policy_model(body: dict[str, Any]) -> PolicyDefinition:
    return validate_draft(body)


# --- agent versions --------------------------------------------------------------------------


def agent_version_id(name: str = "support-bot/v3", cloud: str = "commercial") -> str:
    return f"{cloud}:{CUSTOMER}:foundry:agent_version:{name}"


def agent_version(
    *,
    name: str = "support-bot/v3",
    lifecycle: str = "draft",
    approval: dict[str, Any] | None = None,
    domain: str = DOMAIN,
) -> AgentVersion:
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
        id=agent_version_id(name),
        customer_id=CUSTOMER,
        domain_id=domain,
        agent_id=f"commercial:{CUSTOMER}:foundry:agent:support-bot",
        lifecycle_status=lifecycle,
        version=1,
        etag="caller-etag",
        approval=approval,
    )
    return AgentVersion.model_validate(raw)


# --- capture policies ------------------------------------------------------------------------


CAPTURE_ID = "support-capture"


def capture_doc(**overrides: Any) -> dict[str, Any]:
    doc: dict[str, Any] = {
        "schema_version": "1.2.0",
        "capture_policy_id": CAPTURE_ID,
        "version": 1,
        "previous_version": None,
        "display_name": "Support bot capture",
        "cloud": "commercial",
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
    doc.update(overrides)
    return doc
