"""PRP-116 item 5 harness: the PRP-22 MCP server with a PRP-105 governance plane installed.

Principals (from the action-plane harness): ALICE steward on FINANCE, CAROL viewer on FINANCE,
ERIN viewer on FINANCE + steward on OPERATIONS, DAVE no policy at all. One open violation per
domain and the bindings of the FINANCE policy (mode ``audit``).
"""

from __future__ import annotations

import copy
import json
import sys
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

_HERE = Path(__file__).resolve().parent
_MCP_API = _HERE.parent / "mcp_api"
if str(_MCP_API) not in sys.path:
    sys.path.insert(0, str(_MCP_API))

import conftest_server as cs  # noqa: E402  # pyright: ignore[reportMissingImports]
from neurosphere_api.authz.read_audit import read_audit_chain_id  # noqa: E402
from neurosphere_api.copilot.tooling import MCP_TOOL_CALL_OPERATION  # noqa: E402
from neurosphere_api.governance.policy.deps import (  # noqa: E402
    STATE_ATTRIBUTE,
    GovernancePolicyPlane,
)
from neurosphere_contracts.audit.v1.audit_record import AuditRecord  # noqa: E402
from neurosphere_core.audit import AuditRepository, domain_audit_chain_id  # noqa: E402
from neurosphere_core.governance.policy import (  # noqa: E402
    InMemoryBindingStore,
    InMemoryPolicyDefinitionStore,
    InMemoryViolationStore,
    binding_points_for,
    dedup_key,
)
from neurosphere_core.governance.policy.models import (  # noqa: E402
    PolicyViolationEvidence,
    TargetRef,
)
from neurosphere_core.governance.policy.store import ViolationObservation  # noqa: E402
from neurosphere_core.scope import IdentityScope  # noqa: E402

CUSTOMER: str = cs.CUSTOMER
FINANCE: str = cs.FINANCE
OPERATIONS: str = cs.OPERATIONS
ALICE: str = cs.ALICE
CAROL: str = cs.CAROL
ERIN: str = cs.ERIN
#: A principal with no policy at all (no grant anywhere).
DAVE: str = "0f1e2d3c-4b5a-4968-8776-655443322110"
SUBJECT: str = cs.TARGET
EXAMPLE = (
    Path(__file__).resolve().parents[4]
    / "packages"
    / "contracts"
    / "schemas"
    / "policy"
    / "v1"
    / "examples"
    / "valid"
    / "policy-definition.all-kinds.json"
)
NOW = datetime(2026, 12, 1, 12, 0, 0, tzinfo=UTC)


def _creator() -> str:
    return f"commercial:{CUSTOMER}:entra:person:p-" + "1" * 64


def _policy(policy_id: str, domain: str) -> dict[str, Any]:
    text = EXAMPLE.read_text(encoding="utf-8").replace(":acme:", f":{CUSTOMER}:")
    body = copy.deepcopy(json.loads(text))
    body["customer_id"] = CUSTOMER
    body.update(
        {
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


def _observation(domain: str, policy_id: str, rule_id: str, rule_kind: str) -> ViolationObservation:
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
        evidence=(
            PolicyViolationEvidence.model_validate(
                {
                    "evidence_kind": "catalog_entity",
                    "ref": SUBJECT,
                    "observed_at": "2026-12-01T10:00:00Z",
                }
            ),
        ),
        run_id="run-" + uuid.uuid4().hex[:8],
        correlation_id="corr-test",
    )


@dataclass
class FakeRequester:
    """PRP-105's exception service stand-in; records what reached it."""

    calls: list[tuple[Any, Any, str]] = field(default_factory=list[tuple[Any, Any, str]])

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
class GovWorld:
    harness: Any
    requester: FakeRequester
    finance_violation: str
    operations_violation: str
    binding_ids: dict[str, str]


async def make_gov_world(*, install: bool = True) -> GovWorld:
    harness = cs.make_harness()
    policies = InMemoryPolicyDefinitionStore()
    finance = await policies.create_draft(_policy("finance-governance", FINANCE))
    await policies.create_draft(_policy("ops-governance", OPERATIONS))
    rule = finance.policy.rules[0]
    violations = InMemoryViolationStore()
    made: list[str] = []
    for domain, policy_id in ((FINANCE, "finance-governance"), (OPERATIONS, "ops-governance")):
        obs = _observation(domain, policy_id, rule.rule_id.root, rule.kind.root)
        key = dedup_key(obs.policy_id, obs.rule_id, obs.subject.canonical_id, obs.evidence_class)
        result = await violations.upsert_observed(key, obs, now=NOW)
        made.append(result.stored.violation.violation_id.root)
    bindings = InMemoryBindingStore()
    stored = await bindings.ensure_bindings(
        finance.policy, binding_points_for(finance.policy), "audit", updated_by=_creator()
    )
    requester = FakeRequester()
    if install:
        fields: dict[str, Any] = dict.fromkeys(GovernancePolicyPlane.__dataclass_fields__)
        fields.update(
            policies=policies,
            violations=violations,
            bindings=bindings,
            exception_requester=requester,
            backend="memory",
            exception_max_days=90,
        )
        plane = GovernancePolicyPlane(**fields)  # pyright: ignore[reportArgumentType]
        setattr(harness.app.state, STATE_ATTRIBUTE, plane)
    harness.app.state.audit_repository = harness.api.audit
    return GovWorld(
        harness=harness,
        requester=requester,
        finance_violation=made[0],
        operations_violation=made[1],
        binding_ids={b.binding.point.root: b.binding.binding_id.root for b in stored},
    )


async def mcp_tool_records(repo: AuditRepository) -> list[AuditRecord]:
    out: list[AuditRecord] = []
    for chain in (
        domain_audit_chain_id(CUSTOMER, FINANCE),
        domain_audit_chain_id(CUSTOMER, OPERATIONS),
        read_audit_chain_id(CUSTOMER),
    ):
        tail = await repo.tail(chain)
        if tail is not None:
            out.extend(await repo.read_range(chain, start=0, limit=tail.sequence + 1))
    return [r for r in out if r.operation == MCP_TOOL_CALL_OPERATION]
