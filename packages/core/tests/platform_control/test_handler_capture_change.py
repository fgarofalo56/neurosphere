"""``capture_policy_change`` handler and its diff grammar (PRP-108 criteria 5 and 10)."""

from __future__ import annotations

from typing import Any

import pytest
from neurosphere_core.actions.platform_control import (
    ACTION_KIND_MISMATCH,
    BAD_CAPTURE_CHANGE_DIFF,
    CAPTURE_STAGE_ALLOWED_FROM,
    CLOUD_BOUNDARY_MISMATCH,
    EFFECT_NEUROSPHERE_STATE,
    EVIDENCE_REQUIRED,
    TARGET_NOT_FOUND,
    TARGET_VERSION_CHANGED,
    CapturePolicyChangeHandler,
    InMemoryPriorStateStore,
    PlatformControlRequest,
    PriorStateStore,
    capture_change_diff,
    capture_change_target,
    capture_change_target_version,
    parse_capture_change_diff,
)
from neurosphere_core.audit import AuditRepository, domain_audit_chain_id
from neurosphere_core.errors import (
    ForbiddenError,
    InvalidSchemaError,
    NotFoundError,
    StaleVersionError,
)
from neurosphere_core.interactions import policy_store
from neurosphere_core.interactions.policy import parse_capture_policy
from neurosphere_core.interactions.policy_store import InMemoryCapturePolicyStore

from .pc_fixtures import (
    CAPTURE_ID,
    CUSTOMER,
    DOMAIN,
    Clock,
    all_text,
    audit_repo,
    capture_doc,
    ctx,
    dom,
    make_scope,
    request,
    wire_diff,
)

KIND = "capture_policy_change"
SCOPE = make_scope([DOMAIN])
TARGET = capture_change_target("commercial", CUSTOMER, CAPTURE_ID)
CHAIN = domain_audit_chain_id(CUSTOMER, DOMAIN)
#: Body values that must never appear in evidence or audit records.
CONTENT_MARKERS = ("otel-gateway", "Support bot capture", "detectors-1.0")


def _handler(
    store: InMemoryCapturePolicyStore,
    audit: AuditRepository,
    cloud: str = "commercial",
    snapshots: PriorStateStore | None = None,
) -> CapturePolicyChangeHandler:
    return CapturePolicyChangeHandler(
        store=store,
        audit=audit,
        snapshots=snapshots or InMemoryPriorStateStore(),
        deployment_cloud=cloud,
        clock=Clock(),
    )


def _request(stage: str, base: int, body: dict[str, Any] | None = None) -> PlatformControlRequest:
    return request(
        KIND,
        TARGET,
        capture_change_target_version(base),
        capture_change_diff(stage, base, body),  # type: ignore[arg-type]
    )


async def _seeded(**doc: Any) -> InMemoryCapturePolicyStore:
    store = InMemoryCapturePolicyStore()
    await store.create(parse_capture_policy(capture_doc(**doc)))
    return store


# --- grammar --------------------------------------------------------------------------------


def test_the_grammar_round_trips_every_stage() -> None:
    body = capture_doc()
    propose = parse_capture_change_diff(capture_change_diff("propose", 0, body))
    activate = parse_capture_change_diff(capture_change_diff("activate", 3))

    assert (propose.stage, propose.base_version, propose.policy) == ("propose", 0, body)
    assert (activate.stage, activate.base_version, activate.policy) == ("activate", 3, None)
    for stage in ("suspend", "retire"):
        assert parse_capture_change_diff(capture_change_diff(stage, 2)).stage == stage  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "operations",
    [
        [{"op": "replace", "path": "/state", "value": "active"}],
        [
            {"op": "test", "path": "/version", "value": 1},
            {"op": "replace", "path": "/state", "value": "proposed"},
        ],
        [
            {"op": "test", "path": "/version", "value": 1},
            {"op": "replace", "path": "/state", "value": "active"},
            {"op": "replace", "path": "/policy", "value": {"capture_policy_id": CAPTURE_ID}},
        ],
        [
            {"op": "test", "path": "/version", "value": 0},
            {"op": "replace", "path": "/state", "value": "active"},
        ],
        [
            {"op": "test", "path": "/version", "value": True},
            {"op": "replace", "path": "/state", "value": "active"},
        ],
        [
            {"op": "test", "path": "/version", "value": 1},
            {"op": "replace", "path": "/state", "value": "enabled"},
        ],
        [
            {"op": "test", "path": "/version", "value": 1},
            {"op": "replace", "path": "/state", "value": "active"},
            {"op": "replace", "path": "/state", "value": "active"},
        ],
    ],
)
def test_every_other_grammar_is_refused(operations: list[dict[str, Any]]) -> None:
    with pytest.raises(InvalidSchemaError) as info:
        parse_capture_change_diff(wire_diff(operations))

    assert info.value.reason == BAD_CAPTURE_CHANGE_DIFF


def test_the_dry_run_transition_table_is_prp_103s() -> None:
    assert dict(CAPTURE_STAGE_ALLOWED_FROM) == dict(policy_store._ALLOWED_FROM)  # pyright: ignore[reportPrivateUsage]


# --- propose and activate -------------------------------------------------------------------


async def test_proposing_a_new_policy_goes_through_prp_103_and_carries_no_content() -> None:
    store, audit = InMemoryCapturePolicyStore(), audit_repo()
    handler = _handler(store, audit)
    run = ctx(SCOPE)
    req = _request("propose", 0, capture_doc())

    assert await handler.current_version(run, req) is None
    planned = await handler.plan(run, req)
    assert await store.get(CAPTURE_ID, customer_id=CUSTOMER) is None
    applied = await handler.apply(run, req)

    stored = await store.get(CAPTURE_ID, customer_id=CUSTOMER)
    assert stored is not None
    assert (stored.policy.version, stored.policy.state) == (1, "proposed")
    assert planned.evidence["effect"] == EFFECT_NEUROSPHERE_STATE
    assert applied.evidence["version_after"] == 1
    observed = await handler.read_back(run, req)
    assert observed.matched, observed.mismatched_paths
    records = await audit.read_range(CHAIN, start=0, limit=50)
    assert [r.operation for r in records] == ["capture_policy.apply", "capture_policy.apply"]
    for blob in (
        planned.evidence,
        applied.evidence,
        observed.observed_state,
        [r.model_dump(mode="json") for r in records],
    ):
        text = all_text(blob)
        for marker in CONTENT_MARKERS:
            assert marker not in text


async def test_activation_stamps_the_executed_intent_and_approval_ids() -> None:
    store, audit = await _seeded(), audit_repo()
    handler = _handler(store, audit)
    run = ctx(SCOPE)
    req = _request("activate", 1)

    applied = await handler.apply(run, req)

    policy = await store.get(CAPTURE_ID, customer_id=CUSTOMER)
    assert policy is not None
    dumped = policy.policy.model_dump(mode="json")
    assert dumped["state"] == "active"
    assert dumped["approved_intent_id"] == run.intent_id
    assert dumped["approved_audit_id"] == run.audit_id
    assert applied.evidence["approved_intent_id"] == run.intent_id
    assert applied.evidence["approved_audit_id"] == run.audit_id
    observed = await handler.read_back(run, req)
    assert observed.matched, observed.mismatched_paths


@pytest.mark.parametrize("ids", ["none", "not_uuid"])
async def test_an_activation_without_approval_ids_is_impossible(ids: str) -> None:
    store, audit = await _seeded(), audit_repo()
    run = (
        ctx(SCOPE, with_ids=False)
        if ids == "none"
        else ctx(SCOPE, intent_id="intent-test-0001", audit_id="audit-test-0001")
    )

    with pytest.raises(InvalidSchemaError) as info:
        await _handler(store, audit).apply(run, _request("activate", 1))

    assert info.value.reason == EVIDENCE_REQUIRED
    still = await store.get(CAPTURE_ID, customer_id=CUSTOMER)
    assert still is not None
    assert (still.policy.version, still.policy.state) == (1, "proposed")


async def test_a_stale_base_version_is_stale_version() -> None:
    store, audit = await _seeded(version=2, previous_version=1), audit_repo()

    with pytest.raises(StaleVersionError) as info:
        await _handler(store, audit).plan(ctx(SCOPE), _request("activate", 1))

    assert info.value.reason == TARGET_VERSION_CHANGED


async def test_a_refused_transition_is_caught_by_the_dry_run() -> None:
    store, audit = await _seeded(), audit_repo()

    with pytest.raises(InvalidSchemaError) as info:
        await _handler(store, audit).plan(ctx(SCOPE), _request("suspend", 1))

    assert info.value.reason == "capture_policy_transition_refused"


async def test_a_mode_change_diff_or_a_wrong_version_is_action_kind_mismatch() -> None:
    store, audit = await _seeded(), audit_repo()
    handler = _handler(store, audit)
    mode_diff = wire_diff(
        [
            {"op": "test", "path": "/mode", "value": "audit"},
            {"op": "replace", "path": "/mode", "value": "enforce"},
        ]
    )
    good = _request("activate", 1)

    with pytest.raises(InvalidSchemaError) as grammar:
        await handler.plan(ctx(SCOPE), PlatformControlRequest(KIND, TARGET, "v1", mode_diff))
    with pytest.raises(InvalidSchemaError) as version:
        await handler.plan(
            ctx(SCOPE), PlatformControlRequest(KIND, TARGET, "v7", good.proposed_diff)
        )

    assert grammar.value.reason == ACTION_KIND_MISMATCH
    assert version.value.reason == ACTION_KIND_MISMATCH


async def test_another_cloud_is_refused_for_the_target_and_for_the_body() -> None:
    store, audit = InMemoryCapturePolicyStore(), audit_repo()
    handler = _handler(store, audit)
    gov_target = capture_change_target("government", CUSTOMER, CAPTURE_ID)
    gov_body = capture_doc(cloud="government", domain_id=dom("support", "government"))
    body_req = _request("propose", 0, gov_body)

    with pytest.raises(ForbiddenError) as target:
        await handler.plan(
            ctx(SCOPE),
            PlatformControlRequest(KIND, gov_target, "v0", body_req.proposed_diff),
        )
    with pytest.raises(ForbiddenError) as body:
        await handler.plan(ctx(SCOPE), body_req)

    assert target.value.reason == CLOUD_BOUNDARY_MISMATCH
    assert body.value.reason == CLOUD_BOUNDARY_MISMATCH
    assert await store.get(CAPTURE_ID, customer_id=CUSTOMER) is None


async def test_a_policy_outside_the_scope_is_not_found() -> None:
    store, audit = await _seeded(), audit_repo()

    with pytest.raises(NotFoundError) as info:
        await _handler(store, audit).plan(
            ctx(make_scope([dom("finance")])), _request("activate", 1)
        )

    assert info.value.reason == TARGET_NOT_FOUND


async def test_read_back_reports_a_mismatch_when_the_store_differs() -> None:
    store, audit = await _seeded(), audit_repo()
    handler = _handler(store, audit)
    run = ctx(SCOPE)
    await handler.apply(run, _request("activate", 1))
    current = await store.get(CAPTURE_ID, customer_id=CUSTOMER)
    assert current is not None
    suspended = parse_capture_policy(
        {**current.policy.model_dump(mode="json"), "state": "suspended", "version": 3}
    )
    await store.replace(suspended, if_match=current.etag)

    observed = await handler.read_back(run, _request("activate", 1))

    assert not observed.matched
    assert set(observed.mismatched_paths) == {"/version", "/state"}


# --- rollback -------------------------------------------------------------------------------


async def test_rollback_restores_the_prior_record_and_is_idempotent() -> None:
    store, audit = await _seeded(), audit_repo()
    handler = _handler(store, audit)
    run = ctx(SCOPE)
    applied = await handler.apply(run, _request("activate", 1))

    first = await handler.rollback(run, applied.target, applied.rollback_token)
    second = await handler.rollback(run, applied.target, applied.rollback_token)

    assert (first.status, second.status) == ("rolled_back", "not_needed")
    restored = await store.get(CAPTURE_ID, customer_id=CUSTOMER)
    assert restored is not None
    dumped = restored.policy.model_dump(mode="json")
    assert (dumped["version"], dumped["previous_version"], dumped["state"]) == (3, 2, "proposed")
    assert dumped["approved_intent_id"] is None
    assert dumped["approved_audit_id"] is None
    assert first.version_after == "v3"


async def test_rollback_of_a_new_proposal_retires_it() -> None:
    store, audit = InMemoryCapturePolicyStore(), audit_repo()
    handler = _handler(store, audit)
    run = ctx(SCOPE)
    applied = await handler.apply(run, _request("propose", 0, capture_doc()))

    outcome = await handler.rollback(run, applied.target, applied.rollback_token)

    assert outcome.status == "rolled_back"
    stored = await store.get(CAPTURE_ID, customer_id=CUSTOMER)
    assert stored is not None
    assert (stored.policy.version, stored.policy.state) == (2, "retired")


async def test_rollback_leaves_a_later_change_alone() -> None:
    store, audit = await _seeded(), audit_repo()
    handler = _handler(store, audit)
    run = ctx(SCOPE)
    applied = await handler.apply(run, _request("activate", 1))
    await handler.apply(ctx(SCOPE), _request("suspend", 2))

    outcome = await handler.rollback(run, applied.target, applied.rollback_token)

    assert outcome.status == "not_needed"
    stored = await store.get(CAPTURE_ID, customer_id=CUSTOMER)
    assert stored is not None
    assert stored.policy.state == "suspended"


async def test_a_client_supplied_previous_version_is_ignored() -> None:
    """A client may send back the body it read; the store names the version really replaced."""
    store, audit = await _seeded(), audit_repo()
    handler = _handler(store, audit)
    body = {**capture_doc(), "version": 40, "previous_version": 39, "display_name": "Renamed"}
    proposal = PlatformControlRequest(KIND, TARGET, "v1", capture_change_diff("propose", 1, body))
    run = ctx(SCOPE)

    await handler.apply(run, proposal)

    stored = await store.get(CAPTURE_ID, customer_id=CUSTOMER)
    assert stored is not None
    assert (stored.policy.version, stored.policy.previous_version) == (2, 1)
    assert (await handler.read_back(run, proposal)).matched
