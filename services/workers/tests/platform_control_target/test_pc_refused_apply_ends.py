"""A refused platform-control apply ends its intent (hosted run 2026-12-28, defect 5).

On hosted, a ``capture_policy_change`` that proposed a NEW policy was refused at apply
(``worker_scope_denied``). The executor then read the target back, the policy did not exist, the
connector answered ``not_found`` and the pass was deferred: the intent stayed ``executing`` and
was picked up again at once, forever. These tests drive that intent, the same intent as an older
release left it in the store, and the approval lookup in front of every platform-control pass.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from neurosphere_connector.write import WriteRequest, WriteTargetRegistry
from neurosphere_core.actions import ExecutionRecord, IntentKey
from neurosphere_core.actions.platform_control import (
    capture_change_diff,
    capture_change_target,
    capture_change_target_version,
)
from neurosphere_core.errors import DependencyTransientError, ForbiddenError
from neurosphere_workers.actions import RETRY_BUDGET_EXHAUSTED, ActionExecutorWorker
from neurosphere_workers.actions.platform_control import (
    APPROVAL_UNRESOLVED,
    WORKER_SCOPE_DENIED,
    PlatformControlDryRunResult,
    PlatformControlExecutor,
)
from neurosphere_workers.runtime import BackoffPolicy

from .pc_target_support import (
    CLOUD,
    CUSTOMER,
    DOMAIN,
    KINDS,
    Change,
    Harness,
    World,
    capture_doc,
    make_scope,
    make_world,
)

NEW_CAPTURE_ID = "new-capture"
SMALL_BUDGET = BackoffPolicy(base_delay_seconds=1, max_delay_seconds=4, max_attempts=3)


class WallClock:
    """Real time plus an offset, so a test can step over a retry delay or a lease."""

    def __init__(self) -> None:
        self.offset = timedelta(0)

    def __call__(self) -> datetime:
        return datetime.now(UTC) + self.offset

    def advance(self, **delta: float) -> None:
        self.offset += timedelta(**delta)


def propose_new_policy() -> Change:
    body = {**capture_doc(), "capture_policy_id": NEW_CAPTURE_ID}
    return Change(
        "capture_policy_change",
        capture_change_target(CLOUD, CUSTOMER, NEW_CAPTURE_ID),
        capture_change_target_version(0),
        capture_change_diff("propose", 0, body),
    )


def lose_the_role_after_the_dry_run(world: World) -> None:
    """The worker may curate when it plans and no longer when it applies."""
    real = world.connector.dry_run

    async def dry_run(request: WriteRequest) -> PlatformControlDryRunResult:
        planned = await real(request)
        world.scopes.scope = make_scope(role="viewer")
        return planned

    world.connector.dry_run = dry_run  # type: ignore[method-assign]


def worker_for(
    h: Harness, world: World, clock: WallClock, worker_id: str = "exec-pc-1", **options: Any
) -> ActionExecutorWorker:
    registry = WriteTargetRegistry()
    registry.register(world.connector)
    executor = PlatformControlExecutor(
        h.service,
        registry,
        approvals=h.approvals,
        execution_control=h.control,
        worker_id=worker_id,
        clock=clock,
        **options,
    )
    return ActionExecutorWorker(executor, h.store, clock=clock)


async def assert_refused(h: Harness, key: IntentKey, reason: str) -> None:
    stored = await h.current(key)
    assert (stored.state, stored.intent.status_reason) == ("failed", reason)
    assert stored.execution is not None
    assert stored.execution.lease_owner is None
    assert stored.execution.verify_matched is None
    last = [e for e in h.auditor.events if e.kind == "after" and e.to_state is not None][-1]
    assert (last.from_state, last.to_state, last.reason) == ("executing", "failed", reason)


async def test_a_refused_proposal_of_a_new_policy_fails_and_is_not_picked_up_again() -> None:
    world, h, clock = await make_world(), Harness(), WallClock()
    lose_the_role_after_the_dry_run(world)
    key = await h.approved(propose_new_policy())
    worker = worker_for(h, world, clock)

    reports = await worker.run_once()

    assert [(r.outcome, r.reason) for r in reports] == [("failed", WORKER_SCOPE_DENIED)]
    await assert_refused(h, key, WORKER_SCOPE_DENIED)
    assert await worker.fetch_batch(None) is None
    clock.advance(hours=1)
    assert await worker.run_once() == []
    assert await world.capture.get(NEW_CAPTURE_ID, customer_id=CUSTOMER) is None
    stored = await h.current(key)
    assert stored.execution is not None
    assert stored.execution.details["operator_attention"] is True
    assert stored.execution.details["verify_error"] == "capture_policy_not_found"


@pytest.mark.parametrize("kind", KINDS)
async def test_a_refused_apply_of_every_platform_control_kind_is_terminal(kind: str) -> None:
    world, h, clock = await make_world(), Harness(), WallClock()
    lose_the_role_after_the_dry_run(world)
    key = await h.approved(world.change(kind))

    reports = await worker_for(h, world, clock).run_once()

    assert [(r.outcome, r.reason) for r in reports] == [("failed", WORKER_SCOPE_DENIED)]
    await assert_refused(h, key, WORKER_SCOPE_DENIED)


@pytest.mark.parametrize("role", ["viewer", "domain_steward"])
async def test_an_intent_an_older_release_left_stuck_ends_on_the_first_pass(role: str) -> None:
    """The hosted record: apply refused and recorded, thousands of attempts, lease released.

    Raising the worker's role must not make it apply now: the refusal stands, and the maker
    drafts the change again.
    """
    world, h, clock = await make_world(make_scope(role=role)), Harness(), WallClock()
    key = await h.approved(propose_new_policy())
    stored = await h.current(key)
    stuck = ExecutionRecord(
        phase="applying",
        attempts=41_000,
        apply_started_at=clock() - timedelta(hours=6),
        last_error=WORKER_SCOPE_DENIED,
        details={"apply_error": WORKER_SCOPE_DENIED, "lease_renewed_at": clock().isoformat()},
    )
    assert stored.etag is not None
    await h.store.replace(stored.model_copy(update={"execution": stuck}), if_match=stored.etag)

    reports = await worker_for(h, world, clock, worker_id="after-restart").run_once()

    assert [(r.outcome, r.reason) for r in reports] == [("failed", WORKER_SCOPE_DENIED)]
    await assert_refused(h, key, WORKER_SCOPE_DENIED)
    assert await world.capture.get(NEW_CAPTURE_ID, customer_id=CUSTOMER) is None


async def test_an_approval_lookup_outage_is_retried_with_a_delay_then_fails() -> None:
    world, h, clock = await make_world(), Harness(), WallClock()
    key = await h.approved(world.change("capture_policy_change"))
    h.approvals.error = DependencyTransientError("down", reason="hitl_store_unavailable")
    worker = worker_for(h, world, clock, retry_policy=SMALL_BUDGET)

    outcomes: list[tuple[str, str | None]] = []
    for _ in range(3):
        outcomes += [(r.outcome, r.reason) for r in await worker.run_once()]
        assert await worker.fetch_batch(None) is None  # never picked up again at once
        clock.advance(minutes=1)

    assert outcomes == [
        ("deferred", APPROVAL_UNRESOLVED),
        ("deferred", APPROVAL_UNRESOLVED),
        ("failed", RETRY_BUDGET_EXHAUSTED),
    ]
    stored = await h.current(key)
    assert stored.state == "failed"
    assert stored.execution is not None
    assert stored.execution.details["last_transient_reason"] == APPROVAL_UNRESOLVED
    assert stored.execution.apply_started_at is None


async def test_a_refused_approval_lookup_is_terminal_and_nothing_is_applied() -> None:
    world, h, clock = await make_world(), Harness(), WallClock()
    key = await h.approved(world.change("capture_policy_change"))
    h.approvals.error = ForbiddenError("no", reason="review_out_of_scope")

    reports = await worker_for(h, world, clock).run_once()

    assert [(r.outcome, r.reason) for r in reports] == [("failed", APPROVAL_UNRESOLVED)]
    stored = await h.current(key)
    assert stored.state == "failed"
    assert stored.execution is not None and stored.execution.apply_started_at is None


async def test_the_emergency_disable_still_holds_the_intent_during_an_approval_outage() -> None:
    world, h, clock = await make_world(), Harness(), WallClock()
    key = await h.approved(world.change("capture_policy_change"))
    h.approvals.error = DependencyTransientError("down", reason="hitl_store_unavailable")
    await h.control.set(
        CUSTOMER, disabled=True, reason="incident_response", changed_by="p-admin01", now=clock()
    )
    worker = worker_for(h, world, clock, retry_policy=SMALL_BUDGET)

    for _ in range(5):
        assert [r.outcome for r in await worker.run_once()] == ["deferred"]
        clock.advance(minutes=1)

    stored = await h.current(key)
    assert stored.state == "executing"
    assert stored.execution is not None and stored.execution.attempts == 0
    assert stored.domain_id == DOMAIN
