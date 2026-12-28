"""PRP-108 item 4: the API composes the SAME ``platform-control`` write target the worker runs.

The real authz, planes and governance builders (in-memory governance backend under
``NS_ENV=local``) over a stub data builder whose catalog is an ``InMemoryCatalogRepository``.
The API's write-target builder reads the governance plane, the catalog and a capture policy
store at startup and passes them to ``register_write_targets(..., platform_control=...)``; each
of the five governance kinds then validates against that connector (not advisory) and its dry
run is labelled ``effect: neurosphere_state``. ``NS_PLATFORM_CONTROL_ENABLED=false`` leaves all
five advisory. The API only plans: nothing here applies. Synthetic data only.
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

import pytest
from authz.authz_helpers import (  # pyright: ignore[reportMissingImports]
    FakeClock,
    make_validator,
)
from neurosphere_api.actions import get_action_plane
from neurosphere_api.actions.dependencies import ActionPlane
from neurosphere_api.governance.policy.deps import STATE_ATTRIBUTE, GovernancePolicyPlane
from neurosphere_api.runtime import CompositionOverrides
from neurosphere_api.runtime.builders import authz as authz_builder
from neurosphere_api.runtime.builders import governance as governance_builder
from neurosphere_api.runtime.builders import planes as planes_builder
from neurosphere_connector.write import WriteRequest, WriteTargetRegistry
from neurosphere_contracts.actions.v1.action_intent import ProposedDiff
from neurosphere_contracts.actions.v1.target_ref import TargetRef
from neurosphere_contracts.catalog.v1.agent_version import AgentVersion
from neurosphere_contracts.scope.v1.identity_scope import IdentityScope as ContractScope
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
from neurosphere_core.actions.targets import PLATFORM_CONTROL_CONNECTOR
from neurosphere_core.auth.revocation import InMemoryRevocationStore
from neurosphere_core.catalog.repo import InMemoryCatalogRepository
from neurosphere_core.errors import ForbiddenError
from neurosphere_core.governance.policy import (
    mode_change_diff,
    mode_change_target,
    mode_change_target_version,
    publish_diff,
    publish_target,
    publish_target_version,
)
from neurosphere_core.governance.policy.validation import validate_draft
from neurosphere_core.interactions.policy import parse_capture_policy
from neurosphere_core.interactions.policy_store import InMemoryCapturePolicyStore
from neurosphere_core.scope import IdentityScope
from neurosphere_workers.actions.platform_control import (
    EFFECT_LABEL,
    WORKER_SCOPE_DENIED,
    WORKER_SCOPE_UNAVAILABLE,
    PlatformControlConnector,
    PlatformControlStores,
    register_platform_control_target,
)
from runtime_api.runtime_helpers import (  # pyright: ignore[reportMissingImports]
    Composed,
    compose,
)
from runtime_planes.planes_helpers import (  # pyright: ignore[reportMissingImports]
    ALICE,
    CUSTOMER,
    FINANCE,
    DataFakes,
    configure_auth_env,
    plane_backends,
    policy_repository,
    stub_data_builder,
)
from starlette.requests import Request

CLOUD: Final = "commercial"
INTENTS: Final = f"/api/v1/actions/domains/{FINANCE}/intents"
CAPTURE_ID: Final = "finance-capture"
PUBLISH_POLICY: Final = "pii-guard"
BINDING_POLICY: Final = "tool-guard"
KINDS: Final = (
    "agent_version_approve",
    "agent_version_suspend",
    "capture_policy_change",
    "governance_policy_publish",
    "enforcement_mode_change",
)
ADVISORY_DETAIL: Final = "no supported write connector for this action; advisory only"
_SCHEMAS: Final = Path(__file__).resolve().parents[4] / "packages" / "contracts" / "schemas"
_ENV_PREFIXES: Final = (
    "NS_AUTH_",
    "NS_STORE_",
    "NS_CORS_",
    "NS_COSMOS_",
    "NS_REVOCATION_",
    "NS_COPILOT_",
    "NS_MCP_",
    "NS_FOUNDRY_",
    "NS_APIM_",
    "NS_GOVPOLICY_",
    "NS_PLATFORM_CONTROL_",
    "NS_WORKER_",
    "NS_WRITE_TARGETS_",
)


def _pseudonym(char: str) -> str:
    return f"p-{char * 64}"


MAKER_ID: Final = f"{CLOUD}:{CUSTOMER}:entra:person:{_pseudonym('b')}"


def executor_scope(
    domains: tuple[str, ...] = (FINANCE,), *, char: str = "a", role: str = "domain_steward"
) -> IdentityScope:
    """The executor's own derived (managed identity) scope; a steward unless told otherwise."""
    payload: dict[str, Any] = {
        "schema_version": "1.0.0",
        "cloud": CLOUD,
        "customer_id": CUSTOMER,
        "principal": {
            "principal_id": f"{CLOUD}:{CUSTOMER}:entra:principal:{_pseudonym(char)}",
            "principal_pseudonym": _pseudonym(char),
            "principal_kind": "managed_identity",
        },
        "roles": [{"role": role, "domain_ids": list(domains)}],
        "allowed_domains": list(domains),
        "allowed_resources": [],
        "policy_version": "v1",
        "derived_at": "2026-01-01T00:00:00Z",
        "scope_hash": "sha256:" + hashlib.sha256(f"steward{char}".encode()).hexdigest(),
    }
    return IdentityScope._from_verified_contract(ContractScope.model_validate(payload))


class FixedScopes:
    """The executor ``ScopeProvider`` override (one fixed scope)."""

    def __init__(self, scope: IdentityScope) -> None:
        self.scope = scope

    async def get(self) -> IdentityScope:
        return self.scope


# -- synthetic documents ------------------------------------------------------------------------

_PII_RULE: Final[dict[str, Any]] = {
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


def _policy_draft(policy_id: str, *, all_kinds: bool = False) -> dict[str, Any]:
    path = _SCHEMAS / "policy" / "v1" / "examples" / "valid" / "policy-definition.all-kinds.json"
    body = json.loads(path.read_text(encoding="utf-8"))
    body.update(
        {
            "policy_id": policy_id,
            "policy_version": 1,
            "previous_version": None,
            "cloud": CLOUD,
            "customer_id": CUSTOMER,
            "domain_id": FINANCE,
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


def _agent_version_doc() -> AgentVersion:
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
        id=f"{CLOUD}:{CUSTOMER}:foundry:agent_version:finance-bot/v3",
        customer_id=CUSTOMER,
        domain_id=FINANCE,
        agent_id=f"{CLOUD}:{CUSTOMER}:foundry:agent:finance-bot",
        lifecycle_status="draft",
        version=1,
        etag="caller-etag",
        approval=None,
    )
    return AgentVersion.model_validate(raw)


def _capture_doc() -> dict[str, Any]:
    return {
        "schema_version": "1.2.0",
        "capture_policy_id": CAPTURE_ID,
        "version": 1,
        "previous_version": None,
        "display_name": "Finance bot capture",
        "cloud": CLOUD,
        "customer_id": CUSTOMER,
        "domain_id": FINANCE,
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
    kind: str
    target: TargetRef
    target_version: str
    diff: ProposedDiff

    def write_request(self) -> WriteRequest:
        return WriteRequest(
            target=self.target, target_version=self.target_version, proposed_diff=self.diff
        )

    def draft_body(self) -> dict[str, Any]:
        return {
            "action_kind": self.kind,
            "target": self.target.model_dump(mode="json"),
            "target_version": self.target_version,
            "proposed_diff": self.diff.model_dump(mode="json", by_alias=True, exclude_unset=True),
            "evidence": [],
            "idempotency_key": f"idem-platform-control-item-four-{self.kind}",
            "channel": "rest",
        }


# -- composition --------------------------------------------------------------------------------


@dataclass
class Stack:
    composed: Composed
    fakes: DataFakes
    catalog: InMemoryCatalogRepository
    capture: InMemoryCapturePolicyStore
    scopes: FixedScopes

    @property
    def app(self) -> Any:
        return self.composed.app

    def governance(self) -> GovernancePolicyPlane:
        plane = getattr(self.app.state, STATE_ATTRIBUTE)
        assert isinstance(plane, GovernancePolicyPlane)
        return plane

    def action_plane(self) -> ActionPlane:
        return get_action_plane(Request({"type": "http", "app": self.app, "headers": []}))


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in sorted(os.environ):
        if name.startswith(_ENV_PREFIXES) or name in ("NS_CLOUD", "NS_SCAN_ENABLED"):
            monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("NS_ENV", "local")
    monkeypatch.setenv("NS_GOVPOLICY_BACKEND", "memory")
    configure_auth_env(monkeypatch)


def compose_stack(*, scopes: bool = True) -> Stack:
    clock = FakeClock()
    catalog = InMemoryCatalogRepository()
    fakes = DataFakes()
    fakes.world.catalog = catalog
    capture = InMemoryCapturePolicyStore()
    fixed = FixedScopes(executor_scope())
    backends = plane_backends(interaction_capture_policy_store=capture)
    if scopes:
        backends["platform_control_scopes"] = fixed
    overrides = CompositionOverrides(
        authenticator=make_validator(clock),
        policy_repository=policy_repository(),
        revocation_store=InMemoryRevocationStore(),
        clock=clock,
        backends=backends,
    )
    chain = (
        authz_builder.BUILDER,
        stub_data_builder(fakes),
        planes_builder.BUILDER,
        governance_builder.BUILDER,
    )
    composed = compose(overrides, builders=chain, clock=clock)
    return Stack(composed=composed, fakes=fakes, catalog=catalog, capture=capture, scopes=fixed)


async def _seed(stack: Stack) -> dict[str, Change]:
    """One target per kind: a draft agent version, a draft policy, an ``audit`` binding and a
    proposed capture policy, all in FINANCE."""
    seeding = executor_scope((FINANCE,), char="d")
    agent = await stack.catalog.create_entity(seeding, _agent_version_doc())
    assert isinstance(agent, AgentVersion)
    plane = stack.governance()
    policy = (await plane.policies.create_draft(_policy_draft(PUBLISH_POLICY))).policy
    binding = (
        await plane.bindings.ensure_bindings(
            validate_draft(_policy_draft(BINDING_POLICY, all_kinds=True)),
            ["tool_call"],
            "audit",
            updated_by=MAKER_ID,
        )
    )[0]
    await stack.capture.create(parse_capture_policy(_capture_doc()))
    return {
        "agent_version_approve": Change(
            "agent_version_approve",
            agent_version_target(agent),
            agent_version_target_version(agent),
            build_approve_diff("draft"),
        ),
        "agent_version_suspend": Change(
            "agent_version_suspend",
            agent_version_target(agent),
            agent_version_target_version(agent),
            build_suspend_diff("draft", "policy_violation"),
        ),
        "capture_policy_change": Change(
            "capture_policy_change",
            capture_change_target(CLOUD, CUSTOMER, CAPTURE_ID),
            capture_change_target_version(1),
            capture_change_diff("activate", 1),
        ),
        "governance_policy_publish": Change(
            "governance_policy_publish",
            publish_target(policy),
            publish_target_version(policy),
            publish_diff("publish", policy),
        ),
        "enforcement_mode_change": Change(
            "enforcement_mode_change",
            mode_change_target(binding.binding),
            mode_change_target_version(binding.version),
            mode_change_diff(binding.binding, "enforce"),
        ),
    }


def _validate(stack: Stack, client: Any, change: Change) -> dict[str, Any]:
    drafted = client.post(INTENTS, json=change.draft_body(), headers=stack.composed.auth(ALICE))
    assert drafted.status_code == 201, drafted.text
    intent_id = drafted.json()["intent"]["intent_id"]
    validated = client.post(f"{INTENTS}/{intent_id}/validate", headers=stack.composed.auth(ALICE))
    assert validated.status_code == 200, validated.text
    view: dict[str, Any] = validated.json()
    return view


def _checks(view: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {c["check_id"]: c for c in view["intent"]["prerequisite_results"]}


# -- tests --------------------------------------------------------------------------------------


@pytest.mark.parametrize("kind", KINDS)
def test_each_kind_validates_against_the_platform_control_connector(kind: str) -> None:
    stack = compose_stack()
    changes = asyncio.run(_seed(stack))
    change = changes[kind]
    with stack.composed.client() as client:
        plane = stack.action_plane()
        assert PLATFORM_CONTROL_CONNECTOR in plane.write_targets.names()  # type: ignore[attr-defined]
        connector = plane.connector_for(kind, FINANCE)
        assert isinstance(connector, PlatformControlConnector)
        view = _validate(stack, client, change)
    assert view["advisory"] is False
    checks = _checks(view)
    assert checks["write_connector_supported"]["status"] == "passed"
    assert checks["target_dry_run"]["status"] == "passed", checks["target_dry_run"]


@pytest.mark.parametrize("kind", KINDS)
def test_the_api_dry_run_is_labelled_a_neurosphere_state_change(kind: str) -> None:
    stack = compose_stack()
    changes = asyncio.run(_seed(stack))
    with stack.composed.client():
        connector = stack.action_plane().connector_for(kind, FINANCE)
    assert connector is not None
    result = asyncio.run(connector.dry_run(changes[kind].write_request()))
    evidence = getattr(result, "evidence", {})
    assert evidence["effect"] == "neurosphere_state"
    assert evidence["effect_label"] == EFFECT_LABEL
    assert evidence["action_kind"] == kind
    assert result.would_change is True


def test_disabled_flag_leaves_every_kind_advisory(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NS_PLATFORM_CONTROL_ENABLED", "false")
    stack = compose_stack()
    changes = asyncio.run(_seed(stack))
    with stack.composed.client() as client:
        plane = stack.action_plane()
        assert plane.write_targets.names() == ()  # type: ignore[attr-defined]
        for kind in KINDS:
            assert plane.connector_for(kind, FINANCE) is None
            view = _validate(stack, client, changes[kind])
            assert view["advisory"] is True
            check = _checks(view)["write_connector_supported"]
            assert check["status"] == "warning"
            assert check["detail"] == ADVISORY_DETAIL
            assert _checks(view)["target_dry_run"]["status"] == "not_applicable"


def test_without_the_governance_plane_nothing_is_registered(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NS_GOVPOLICY_ENABLED", "false")
    stack = compose_stack()
    with stack.composed.client():
        plane = stack.action_plane()
        assert plane.write_targets.names() == ()  # type: ignore[attr-defined]
        assert all(plane.connector_for(kind, FINANCE) is None for kind in KINDS)


def test_the_api_registers_the_same_connector_class_the_worker_does() -> None:
    stack = compose_stack()
    with stack.composed.client():
        api_registry = stack.action_plane().write_targets
        assert isinstance(api_registry, WriteTargetRegistry)
        api_connector = api_registry.get(PLATFORM_CONTROL_CONNECTOR)
    plane = stack.governance()
    worker_registry = WriteTargetRegistry()
    stores = PlatformControlStores(
        policies=plane.policies,
        bindings=plane.bindings,
        lifecycle=plane.lifecycle,
        capture_policies=stack.capture,
        catalog=stack.catalog,
        snapshots=InMemoryPriorStateStore(),
        audit=plane.audit,
        scopes=stack.scopes,
        deployment_cloud=CLOUD,
    )
    registered = register_platform_control_target(worker_registry, stores)
    assert registered
    worker_connector = worker_registry.get(PLATFORM_CONTROL_CONNECTOR)
    assert type(api_connector) is type(worker_connector) is PlatformControlConnector
    assert api_connector.manifest == worker_connector.manifest


def test_a_target_in_another_cloud_is_refused_at_dry_run() -> None:
    stack = compose_stack()
    changes = asyncio.run(_seed(stack))
    approve = changes["agent_version_approve"]
    government = TargetRef(
        canonical_id=approve.target.canonical_id.replace(CLOUD, "government", 1),
        entity_type="agent_version",
    )
    with stack.composed.client():
        connector = stack.action_plane().connector_for("agent_version_approve", FINANCE)
    assert connector is not None
    with pytest.raises(ForbiddenError) as refused:
        asyncio.run(
            connector.dry_run(
                WriteRequest(
                    target=government,
                    target_version=approve.target_version,
                    proposed_diff=approve.diff,
                )
            )
        )
    assert refused.value.reason == "cloud_boundary_mismatch"


def test_without_the_executor_identity_the_dry_run_is_a_definite_refusal() -> None:
    stack = compose_stack(scopes=False)  # no override, NS_WORKER_OBJECT_ID unset
    changes = asyncio.run(_seed(stack))
    with stack.composed.client() as client:
        connector = stack.action_plane().connector_for("agent_version_approve", FINANCE)
        assert isinstance(connector, PlatformControlConnector)
        view = _validate(stack, client, changes["agent_version_approve"])
    check = _checks(view)["target_dry_run"]
    assert check["status"] == "failed"
    assert WORKER_SCOPE_UNAVAILABLE in (check.get("detail") or "")


@pytest.mark.parametrize("kind", KINDS)
def test_a_worker_that_cannot_curate_fails_validation_not_apply(kind: str) -> None:
    """Issue #732: the hosted worker held ``viewer``; the proposal must not validate."""
    stack = compose_stack()
    changes = asyncio.run(_seed(stack))
    stack.scopes.scope = executor_scope((FINANCE,), role="viewer")
    with stack.composed.client() as client:
        view = _validate(stack, client, changes[kind])
    assert view["intent"]["state"] == "failed"
    check = _checks(view)["target_dry_run"]
    assert (check["status"], check["detail"]) == ("failed", WORKER_SCOPE_DENIED)
