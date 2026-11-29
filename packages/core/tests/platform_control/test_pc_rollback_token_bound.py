"""Bounded rollback tokens and prior-state snapshots (PRP-108 item 1, criteria 3, 5 and 6).

The executor keeps a handler's token as ``ApplyResult.rollback_token`` (at most 1024
characters), so every handler's token must fit with the largest input the contracts allow; the
prior record lives in a :class:`PriorStateStore` written BEFORE the store write.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

import pytest
from neurosphere_contracts.actions.v1.target_ref import TargetRef
from neurosphere_contracts.catalog.v1.agent_version import AgentVersion
from neurosphere_core.actions.platform_control import (
    INVALID_SNAPSHOT_KEY,
    PRIOR_STATE_CONFLICT,
    ROLLBACK_TOKEN_INVALID,
    ROLLBACK_TOKEN_MAX_CHARS,
    ROLLBACK_TOKEN_TOO_LARGE,
    ROLLBACK_UNAVAILABLE,
    AgentVersionHandler,
    CapturePolicyChangeHandler,
    EnforcementModeChangeHandler,
    GovernancePolicyPublishHandler,
    InMemoryPriorStateStore,
    JSONValue,
    PlatformControlRequest,
    PriorStateStore,
    _common,
    agent_version_target,
    agent_version_target_version,
    build_approve_diff,
    build_suspend_diff,
    capture_change_diff,
    capture_change_target,
    capture_change_target_version,
    snapshot_key,
)
from neurosphere_core.audit import AuditRepository
from neurosphere_core.catalog.repo import InMemoryCatalogRepository
from neurosphere_core.errors import (
    CapabilityUnavailableError,
    InternalError,
    InvalidSchemaError,
    StaleVersionError,
)
from neurosphere_core.governance.policy import (
    InMemoryBindingStore,
    StoredPolicy,
    mode_change_diff,
    mode_change_target,
    mode_change_target_version,
    publish_diff,
    publish_target,
    publish_target_version,
)
from neurosphere_core.governance.policy.lifecycle import binding_points_for
from neurosphere_core.interactions.policy import parse_capture_policy
from neurosphere_core.interactions.policy_store import InMemoryCapturePolicyStore

from .pc_fixtures import (
    CUSTOMER,
    DOMAIN,
    OTHER_DOMAIN,
    Clock,
    PolicyWorld,
    agent_version,
    audit_repo,
    capture_doc,
    ctx,
    make_scope,
    person,
    policy_draft,
    policy_model,
    policy_world,
    request,
    synthetic_id,
)

SCOPE = make_scope([DOMAIN, OTHER_DOMAIN])
MAX = ROLLBACK_TOKEN_MAX_CHARS
#: A 64-character slug: the schema maximum of a policy, capture policy or dictionary id.
LONG_SLUG = "s" + "x" * 63
#: Credential categories can never be kept, so every other category is the maximal list.
KEPT_MAX = [
    "payment_card",
    "iban",
    "us_ssn",
    "email_address",
    "phone_number",
    "ip_address",
    "mac_address",
    "guid",
    "customer_dictionary_term",
    "customer_identifier_pattern",
    "other",
]


class FailingPriorStateStore:
    """A snapshot store that is down: a handler that writes it first writes nothing else."""

    def __init__(self) -> None:
        self.calls = 0

    async def put(self, customer_id: str, key: str, payload: Mapping[str, JSONValue]) -> None:
        self.calls += 1
        raise RuntimeError("snapshot store unavailable")

    async def get(self, customer_id: str, key: str) -> Mapping[str, JSONValue] | None:
        return None


def _within_cap(token: str) -> int:
    assert token.startswith("pc1:")
    assert len(token) <= MAX
    return len(token)


def _person(length: int = 512) -> str:
    prefix = f"commercial:{CUSTOMER}:entra:person:"
    return prefix + "p" * (length - len(prefix))


# --- the snapshot store ----------------------------------------------------------------------


async def test_the_in_memory_store_is_create_only_and_partitioned_by_customer() -> None:
    store = InMemoryPriorStateStore()
    key = snapshot_key("capture_policy_change", "intent-test-0001")
    payload: dict[str, JSONValue] = {"target_id": "t", "prior": {"state": "proposed"}}

    await store.put(CUSTOMER, key, payload)
    await store.put(CUSTOMER, key, {"prior": {"state": "proposed"}, "target_id": "t"})
    with pytest.raises(StaleVersionError) as conflict:
        await store.put(CUSTOMER, key, {"target_id": "t", "prior": None})

    assert conflict.value.reason == PRIOR_STATE_CONFLICT
    mine = await store.get(CUSTOMER, key)
    theirs = await store.get("other-customer", key)
    assert mine == payload
    assert theirs is None
    assert len(store) == 1
    assert isinstance(store, PriorStateStore)


@pytest.mark.parametrize("key", ["", "k" * 256, "kind:intent/one", "kind:intent?x", "a#b"])
async def test_a_key_a_document_id_cannot_hold_is_refused(key: str) -> None:
    store = InMemoryPriorStateStore()

    with pytest.raises(InvalidSchemaError) as info:
        await store.put(CUSTOMER, key, {"target_id": "t"})

    assert info.value.reason == INVALID_SNAPSHOT_KEY


def test_the_key_names_the_kind_and_the_intent() -> None:
    assert snapshot_key("agent_version_approve", "intent-test-0001") == (
        "agent_version_approve:intent-test-0001"
    )


# --- the token guard -------------------------------------------------------------------------


def test_a_token_over_the_cap_is_refused_with_a_closed_reason() -> None:
    fits = _common.encode_token("capture_policy_change", {"target_id": "t" * 900})
    assert len(fits) <= MAX

    with pytest.raises(InternalError) as info:
        _common.encode_token("capture_policy_change", {"target_id": "t" * MAX})

    assert info.value.reason == ROLLBACK_TOKEN_TOO_LARGE


@pytest.mark.parametrize(
    ("kind", "payload"),
    [
        (
            "capture_policy_change",
            {"capture_policy_id": LONG_SLUG, "version_after": 2**63},
        ),
        (
            "governance_policy_publish",
            {"stage": "publish", "policy_id": LONG_SLUG, "policy_version": 2**63},
        ),
        (
            "enforcement_mode_change",
            {"binding_id": LONG_SLUG, "prior_mode": "enforce", "version_after": 2**63},
        ),
        ("agent_version_approve", {"etag_after": _common.digest_of("e" * 4096)}),
        ("agent_version_suspend", {"etag_after": _common.digest_of("e" * 4096)}),
    ],
)
def test_every_token_shape_fits_with_a_maximal_target(kind: str, payload: dict[str, Any]) -> None:
    """The structural bound: a 512-character target id (the TargetRef maximum), slugs at 64,
    the longest snapshot key and the largest integers still fit; the guard never fires."""
    body: dict[str, Any] = {"target_id": "c" * 512, **payload}
    if kind != "enforcement_mode_change":
        body["snapshot_key"] = snapshot_key(kind, synthetic_id())

    _within_cap(_common.encode_token(kind, body))


# --- capture_policy_change -------------------------------------------------------------------


def _max_capture_doc(**overrides: Any) -> dict[str, Any]:
    doc = capture_doc(
        capture_policy_id=LONG_SLUG,
        display_name="D" * 128,
        source_ids=[f"{i:03d}" + "s" * 125 for i in range(64)],
        parts=["prompt", "response", "tool_input", "tool_output", "system_instructions"],
        detector_set_version="d" * 64,
        customer_dictionary_ids=[f"{i:02d}" + "w" * 62 for i in range(16)],
        redaction_mode="redact_listed",
        kept_categories=KEPT_MAX,
        retention_class="r" * 64,
    )
    doc.update(overrides)
    return doc


def _capture_handler(
    store: InMemoryCapturePolicyStore, audit: AuditRepository, snapshots: PriorStateStore
) -> CapturePolicyChangeHandler:
    return CapturePolicyChangeHandler(
        store=store,
        audit=audit,
        snapshots=snapshots,
        deployment_cloud="commercial",
        clock=Clock(),
    )


def _capture_request(stage: str, base: int, body: dict[str, Any] | None = None) -> Any:
    return request(
        "capture_policy_change",
        capture_change_target("commercial", CUSTOMER, LONG_SLUG),
        capture_change_target_version(base),
        capture_change_diff(stage, base, body),  # type: ignore[arg-type]
    )


async def _max_capture_store() -> InMemoryCapturePolicyStore:
    store = InMemoryCapturePolicyStore()
    await store.create(parse_capture_policy(_max_capture_doc()))
    return store


async def test_capture_token_is_bounded_with_every_list_at_its_schema_maximum() -> None:
    store, snapshots = await _max_capture_store(), InMemoryPriorStateStore()
    handler = _capture_handler(store, audit_repo(), snapshots)
    run = ctx(SCOPE)

    applied = await handler.apply(run, _capture_request("activate", 1))

    _within_cap(applied.rollback_token)
    assert run.intent_id is not None
    snapshot = await snapshots.get(CUSTOMER, snapshot_key("capture_policy_change", run.intent_id))
    assert snapshot is not None
    assert set(snapshot) == {"target_id", "capture_policy_id", "prior"}
    # The prior record alone is far over the cap: in the token it would fail after the write.
    assert len(json.dumps(snapshot["prior"])) > 8 * MAX
    outcome = await handler.rollback(run, applied.target, applied.rollback_token)
    assert outcome.status == "rolled_back"
    restored = await store.get(LONG_SLUG, customer_id=CUSTOMER)
    assert restored is not None
    assert restored.policy.state == "proposed"
    assert len(restored.policy.model_dump(mode="json")["source_ids"]) == 64


async def test_capture_token_is_bounded_when_proposing_a_maximal_body() -> None:
    store = InMemoryCapturePolicyStore()
    handler = _capture_handler(store, audit_repo(), InMemoryPriorStateStore())

    applied = await handler.apply(ctx(SCOPE), _capture_request("propose", 0, _max_capture_doc()))

    _within_cap(applied.rollback_token)


async def test_capture_snapshot_is_written_before_the_store_write() -> None:
    store, failing = await _max_capture_store(), FailingPriorStateStore()
    handler = _capture_handler(store, audit_repo(), failing)

    with pytest.raises(RuntimeError):
        await handler.apply(ctx(SCOPE), _capture_request("activate", 1))

    assert failing.calls == 1
    stored = await store.get(LONG_SLUG, customer_id=CUSTOMER)
    assert stored is not None
    assert (stored.policy.version, stored.policy.state) == (1, "proposed")


async def test_capture_rollback_without_its_snapshot_is_refused_and_writes_nothing() -> None:
    store, audit = await _max_capture_store(), audit_repo()
    run = ctx(SCOPE)
    applied = await _capture_handler(store, audit, InMemoryPriorStateStore()).apply(
        run, _capture_request("activate", 1)
    )
    blind = _capture_handler(store, audit, InMemoryPriorStateStore())

    with pytest.raises(CapabilityUnavailableError) as info:
        await blind.rollback(run, applied.target, applied.rollback_token)

    assert info.value.reason == ROLLBACK_UNAVAILABLE
    stored = await store.get(LONG_SLUG, customer_id=CUSTOMER)
    assert stored is not None
    assert (stored.policy.version, stored.policy.state) == (2, "active")


async def test_a_token_naming_another_kinds_snapshot_is_refused() -> None:
    store, audit, snapshots = await _max_capture_store(), audit_repo(), InMemoryPriorStateStore()
    handler = _capture_handler(store, audit, snapshots)
    run = ctx(SCOPE)
    applied = await handler.apply(run, _capture_request("activate", 1))
    body = json.loads(applied.rollback_token[len("pc1:") :])
    body["snapshot_key"] = "agent_version_approve:intent-test-0001"
    forged = "pc1:" + json.dumps(body)

    with pytest.raises(InvalidSchemaError) as info:
        await handler.rollback(run, applied.target, forged)

    assert info.value.reason == ROLLBACK_TOKEN_INVALID


# --- governance_policy_publish ---------------------------------------------------------------


def _publish_handler(
    world: PolicyWorld, snapshots: PriorStateStore
) -> GovernancePolicyPublishHandler:
    return GovernancePolicyPublishHandler(
        policies=world.policies,
        bindings=world.bindings,
        lifecycle=world.lifecycle,
        catalog=world.catalog,
        snapshots=snapshots,
        deployment_cloud="commercial",
        clock=world.clock,
    )


def _publish_request(stored: StoredPolicy) -> PlatformControlRequest:
    policy = stored.policy
    return request(
        "governance_policy_publish",
        publish_target(policy),
        publish_target_version(policy),
        publish_diff("publish", policy),
    )


async def _many_bindings(world: PolicyWorld, count: int) -> None:
    """``count`` target-bound bindings of the published v1 (the binding count is unbounded)."""
    v1 = await world.policies.get(CUSTOMER, LONG_SLUG, version=1)
    assert v1 is not None
    points = list(binding_points_for(v1.policy))
    for i in range(count):
        target = TargetRef(
            canonical_id=f"commercial:{CUSTOMER}:foundry:agent:agent-{i:03d}",
            entity_type="agent",
        )
        await world.bindings.ensure_bindings(
            v1.policy, points, "audit", updated_by=person("b"), target=target
        )


async def _modes(world: PolicyWorld) -> dict[str, str | None]:
    return {
        b.binding.binding_id.root: b.binding.mode.root if b.binding.mode else None
        for b in await world.bindings.list(CUSTOMER)
    }


async def test_publish_token_is_bounded_with_sixty_bindings() -> None:
    world, snapshots = policy_world(), InMemoryPriorStateStore()
    handler = _publish_handler(world, snapshots)
    first = await world.policies.create_draft(policy_draft(policy_id=LONG_SLUG))
    await handler.apply(ctx(SCOPE), _publish_request(first))
    await _many_bindings(world, 60)
    before = await _modes(world)
    assert len(before) >= 60
    second = await world.policies.create_draft(policy_draft(policy_id=LONG_SLUG, version=2))
    run = ctx(SCOPE)

    applied = await handler.apply(run, _publish_request(second))

    _within_cap(applied.rollback_token)
    assert run.intent_id is not None
    snapshot = await snapshots.get(
        CUSTOMER, snapshot_key("governance_policy_publish", run.intent_id)
    )
    assert snapshot is not None
    assert len(snapshot["prior_modes"]) == len(before)  # type: ignore[arg-type]
    assert len(json.dumps(snapshot["prior_modes"])) > 2 * MAX
    outcome = await handler.rollback(run, applied.target, applied.rollback_token)
    assert outcome.status == "rolled_back"
    after = await _modes(world)
    assert after == before
    rolled = await world.policies.get(CUSTOMER, LONG_SLUG, version=2)
    assert rolled is not None
    assert rolled.policy.status == "retired"


async def test_publish_snapshot_is_written_before_the_store_write() -> None:
    world, failing = policy_world(), FailingPriorStateStore()
    stored = await world.policies.create_draft(policy_draft(policy_id=LONG_SLUG))

    with pytest.raises(RuntimeError):
        await _publish_handler(world, failing).apply(ctx(SCOPE), _publish_request(stored))

    assert failing.calls == 1
    after = await world.policies.get(CUSTOMER, LONG_SLUG, version=1)
    assert after is not None
    assert after.policy.status == "draft"
    bindings = await world.bindings.list(CUSTOMER)
    assert bindings == []


async def test_publish_rollback_without_its_snapshot_is_refused_and_writes_nothing() -> None:
    world = policy_world()
    stored = await world.policies.create_draft(policy_draft(policy_id=LONG_SLUG))
    run = ctx(SCOPE)
    applied = await _publish_handler(world, InMemoryPriorStateStore()).apply(
        run, _publish_request(stored)
    )
    modes = await _modes(world)

    with pytest.raises(CapabilityUnavailableError) as info:
        await _publish_handler(world, InMemoryPriorStateStore()).rollback(
            run, applied.target, applied.rollback_token
        )

    assert info.value.reason == ROLLBACK_UNAVAILABLE
    after = await world.policies.get(CUSTOMER, LONG_SLUG, version=1)
    assert after is not None
    assert after.policy.status == "published"
    modes_after = await _modes(world)
    assert modes_after == modes


# --- enforcement_mode_change -----------------------------------------------------------------


async def test_mode_change_token_is_bounded() -> None:
    store = InMemoryBindingStore(cloud="commercial")  # type: ignore[arg-type]
    policy = policy_model(policy_draft(policy_id=LONG_SLUG, all_kinds=True))
    made = await store.ensure_bindings(policy, ["tool_call"], "audit", updated_by=person("b"))
    binding = made[0]
    handler = EnforcementModeChangeHandler(
        bindings=store, deployment_cloud="commercial", clock=Clock()
    )
    applied = await handler.apply(
        ctx(SCOPE),
        request(
            "enforcement_mode_change",
            mode_change_target(binding.binding),
            mode_change_target_version(binding.version),
            mode_change_diff(binding.binding, "enforce"),
        ),
    )

    _within_cap(applied.rollback_token)


# --- agent_version_approve / agent_version_suspend -------------------------------------------


def _max_approval(state: str) -> dict[str, Any]:
    return {
        "state": state,
        "requested_at": "2026-11-20T09:00:00.123456789Z",
        "decided_at": "2026-11-21T09:00:00.123456789Z",
        "decided_by": _person(),
        "intent_id": synthetic_id(),
        "audit_id": synthetic_id(),
        "policy_id": LONG_SLUG,
        "policy_version": 2**31,
        "reason_code": "r" + "x" * 63,
    }


def _max_name() -> str:
    """The longest agent version name: the canonical id reaches the 512-character maximum."""
    prefix = f"commercial:{CUSTOMER}:foundry:agent_version:"
    return "n" * (512 - len(prefix))


async def _agent_world(
    lifecycle: str, approval: dict[str, Any]
) -> tuple[InMemoryCatalogRepository, AgentVersion]:
    repo = InMemoryCatalogRepository()
    created = await repo.create_entity(
        SCOPE, agent_version(name=_max_name(), lifecycle=lifecycle, approval=approval)
    )
    assert isinstance(created, AgentVersion)
    assert len(created.id) == 512
    return repo, created


def _agent_handler(
    repo: InMemoryCatalogRepository, snapshots: PriorStateStore
) -> AgentVersionHandler:
    return AgentVersionHandler(
        catalog=repo, snapshots=snapshots, deployment_cloud="commercial", clock=Clock()
    )


def _approve(entity: AgentVersion) -> PlatformControlRequest:
    return request(
        "agent_version_approve",
        agent_version_target(entity),
        agent_version_target_version(entity),
        build_approve_diff(
            entity.lifecycle_status.root, policy_id="p" + "y" * 63, policy_version=2**31
        ),
    )


def _suspend(entity: AgentVersion) -> PlatformControlRequest:
    return request(
        "agent_version_suspend",
        agent_version_target(entity),
        agent_version_target_version(entity),
        build_suspend_diff(entity.lifecycle_status.root, "s" + "z" * 63),
    )


async def _entity(repo: InMemoryCatalogRepository, entity: AgentVersion) -> AgentVersion:
    found = await repo.get_entity(SCOPE, entity.id)
    assert isinstance(found, AgentVersion)
    return found


@pytest.mark.parametrize(
    ("kind", "lifecycle", "prior_state"),
    [
        ("agent_version_approve", "draft", "pending"),
        ("agent_version_suspend", "active", "approved"),
    ],
)
async def test_agent_version_token_is_bounded_with_every_field_at_its_maximum(
    kind: str, lifecycle: str, prior_state: str
) -> None:
    repo, entity = await _agent_world(lifecycle, _max_approval(prior_state))
    snapshots = InMemoryPriorStateStore()
    handler = _agent_handler(repo, snapshots)
    run = ctx(SCOPE, decided_by=_person())
    change = _approve(entity) if kind == "agent_version_approve" else _suspend(entity)

    applied = await handler.apply(run, change)

    _within_cap(applied.rollback_token)
    assert run.intent_id is not None
    snapshot = await snapshots.get(CUSTOMER, snapshot_key(kind, run.intent_id))
    assert snapshot is not None
    assert snapshot["prior_lifecycle"] == lifecycle
    outcome = await handler.rollback(run, applied.target, applied.rollback_token)
    again = await handler.rollback(run, applied.target, applied.rollback_token)
    assert (outcome.status, again.status) == ("rolled_back", "not_needed")
    restored = (await _entity(repo, entity)).model_dump(mode="json")
    assert restored["approval"]["state"] == prior_state
    assert restored["approval"]["decided_by"] == _person()
    assert restored["lifecycle_status"] == lifecycle


async def test_agent_version_snapshot_is_written_before_the_catalog_write() -> None:
    repo, entity = await _agent_world("draft", _max_approval("pending"))
    failing = FailingPriorStateStore()

    with pytest.raises(RuntimeError):
        await _agent_handler(repo, failing).apply(ctx(SCOPE), _approve(entity))

    assert failing.calls == 1
    after = await _entity(repo, entity)
    assert after.etag.root == entity.etag.root
    assert after.lifecycle_status.root == "draft"


async def test_agent_version_rollback_without_its_snapshot_is_refused_and_writes_nothing() -> None:
    repo, entity = await _agent_world("draft", _max_approval("pending"))
    run = ctx(SCOPE)
    applied = await _agent_handler(repo, InMemoryPriorStateStore()).apply(run, _approve(entity))
    written = await _entity(repo, entity)

    with pytest.raises(CapabilityUnavailableError) as info:
        await _agent_handler(repo, InMemoryPriorStateStore()).rollback(
            run, applied.target, applied.rollback_token
        )

    assert info.value.reason == ROLLBACK_UNAVAILABLE
    unchanged = await _entity(repo, entity)
    assert unchanged.etag.root == written.etag.root
