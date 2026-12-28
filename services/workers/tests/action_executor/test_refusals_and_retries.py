"""Refusals end an intent; transient failures retry with a delay and a bound; nothing loops.

The rules are the executor's, so they hold for every action kind and connector. The
platform-control reproduction of the hosted incident is in
``platform_control_target/test_pc_refused_apply_ends.py``.
"""

from __future__ import annotations

import asyncio
import itertools
from datetime import datetime, timedelta

import pytest
from neurosphere_connector.write import ApplyResult, DryRunResult, WriteRequest
from neurosphere_core.actions import ExecutionRecord, IntentKey
from neurosphere_core.errors import (
    DependencyTransientError,
    ForbiddenError,
    InvalidSchemaError,
    NeuroSphereError,
    NotFoundError,
)
from neurosphere_workers.actions import (
    APPLY_NOT_OBSERVED,
    DEFAULT_LEASE,
    DEFAULT_RETRY_POLICY,
    EXECUTOR_ERROR,
    LEASE_LOST,
    MAX_LOCAL_PAUSE,
    RETRY_BUDGET_EXHAUSTED,
    ROLLBACK_FAILED,
    ActionExecutorWorker,
    ExecutionReport,
)
from neurosphere_workers.actions.executor import retry_not_before
from neurosphere_workers.runtime import BackoffPolicy

from .executor_support import (
    CUSTOMER,
    CountingConnector,
    Harness,
    SimulatedCrash,
    draft_request,
    phase_is,
)

BUDGET = BackoffPolicy(base_delay_seconds=10, max_delay_seconds=40, max_attempts=4)
OUTAGE = DependencyTransientError(reason="target_unreachable")


def make_worker(h: Harness, worker_id: str = "exec-1") -> ActionExecutorWorker:
    return ActionExecutorWorker(h.executor(worker_id, retry_policy=BUDGET), h.store, clock=h.clock)


async def record(h: Harness, key: IntentKey) -> ExecutionRecord:
    stored = await h.current(key)
    assert stored.execution is not None
    return stored.execution


async def drain(
    h: Harness, worker: ActionExecutorWorker, passes: int = 50
) -> list[ExecutionReport]:
    """Poll once a second of fake time per idle fetch, up to ``passes`` passes."""
    reports: list[ExecutionReport] = []
    for _ in range(3600):
        reports += await worker.run_once()
        if len(reports) >= passes:
            break
        h.clock.advance(timedelta(seconds=1))
    return reports


@pytest.mark.parametrize(
    "refusal",
    [
        ForbiddenError(reason="scope_denied"),
        InvalidSchemaError(reason="diff_refused"),
        NotFoundError(reason="target_not_found"),
    ],
)
@pytest.mark.parametrize("read_back", [None, NotFoundError(reason="target_not_found")])
async def test_a_refused_apply_is_terminal_with_its_own_reason(
    refusal: NeuroSphereError, read_back: NeuroSphereError | None
) -> None:
    h = Harness()
    key = await h.executing()
    h.connector.apply_error = refusal
    h.connector.verify_error = read_back
    worker = make_worker(h)

    reports = await drain(h, worker, passes=5)

    assert [(r.outcome, r.reason) for r in reports] == [("failed", refusal.reason)]
    assert h.connector.calls == ["dry_run", "apply", "verify"]
    assert h.final_transition() == ("executing", "failed", refusal.reason)
    done = await record(h, key)
    assert (done.phase, done.last_error, done.verify_matched) == ("done", refusal.reason, None)


async def test_a_refused_read_back_after_a_refused_apply_flags_the_operator() -> None:
    """Forbidden (unlike not found) says nothing about the target, so a person must look."""
    h = Harness()
    key = await h.executing()
    h.connector.apply_error = ForbiddenError(reason="scope_denied")
    h.connector.verify_error = ForbiddenError(reason="read_denied")

    report = await h.executor().execute(key)

    assert (report.outcome, report.reason) == ("failed", "scope_denied")
    details = (await record(h, key)).details
    assert details["operator_attention"] is True
    assert details["verify_error"] == "read_denied"


async def test_an_applied_change_whose_read_back_is_refused_is_rolled_back() -> None:
    h = Harness()
    key = await h.executing()
    h.connector.verify_error = ForbiddenError(reason="read_denied")

    report = await h.executor().execute(key)

    assert (report.outcome, report.reason) == ("rolled_back", "verification_failed")
    assert h.connector.calls == ["dry_run", "apply", "verify", "rollback"]
    assert h.connector.state["properties"]["model"]["name"] == "gpt-4o"
    assert (await record(h, key)).verify_matched is None


async def test_transient_dry_run_failures_back_off_and_then_fail_the_intent() -> None:
    h = Harness()
    key = await h.executing()
    h.connector.dry_run_error = OUTAGE
    worker = make_worker(h)
    started: list[datetime] = []
    reports: list[ExecutionReport] = []
    for _ in range(600):
        passed = await worker.run_once()
        if passed:
            started.append(h.clock())
            reports += passed
        h.clock.advance(timedelta(seconds=1))

    assert [(r.outcome, r.reason) for r in reports] == [
        ("deferred", "target_unreachable"),
        ("deferred", "target_unreachable"),
        ("deferred", "target_unreachable"),
        ("failed", RETRY_BUDGET_EXHAUSTED),
    ]
    waits = [(b - a).total_seconds() for a, b in itertools.pairwise(started)]
    assert waits == [10, 20, 40]
    assert h.connector.count("apply") == 0
    assert h.final_transition() == ("executing", "failed", RETRY_BUDGET_EXHAUSTED)
    done = await record(h, key)
    assert done.details["last_transient_reason"] == "target_unreachable"
    assert "operator_attention" not in done.details


async def test_a_retry_delay_holds_for_another_worker_after_a_restart() -> None:
    h = Harness()
    key = await h.executing()
    h.connector.dry_run_error = OUTAGE
    await make_worker(h).run_once()
    h.connector.dry_run_error = None

    restarted = make_worker(h, "exec-2")
    assert await restarted.fetch_batch(None) is None
    h.clock.advance(timedelta(seconds=10))
    assert [r.outcome for r in await restarted.run_once()] == ["succeeded"]
    assert (await record(h, key)).verify_matched is True


async def test_the_read_back_gets_a_fresh_budget_and_the_last_failure_rolls_back() -> None:
    h = Harness()
    key = await h.executing()
    worker = make_worker(h)
    h.connector.dry_run_error = OUTAGE
    for _ in range(3):
        assert [r.outcome for r in await worker.run_once()] == ["deferred"]
        h.clock.advance(timedelta(minutes=1))
    h.connector.dry_run_error = None
    h.connector.verify_error = OUTAGE

    reports = await drain(h, worker, passes=10)

    assert [r.outcome for r in reports] == ["deferred"] * 3 + ["rolled_back"]
    assert (h.connector.count("apply"), h.connector.count("rollback")) == (1, 1)
    assert (await record(h, key)).verify_matched is None


async def test_an_outage_that_also_blocks_the_rollback_ends_failed_and_flagged() -> None:
    h = Harness()
    key = await h.executing()
    h.connector.verify_error = OUTAGE
    h.connector.rollback_error = OUTAGE

    reports = await drain(h, make_worker(h), passes=10)

    assert [(r.outcome, r.reason) for r in reports][-1] == ("failed", ROLLBACK_FAILED)
    assert len(reports) == BUDGET.max_attempts
    assert (await record(h, key)).details["operator_attention"] is True


async def test_an_apply_of_unknown_outcome_waits_for_the_window_then_ends() -> None:
    """Crash in the apply and a read-back that is refused: never failed while the apply of the
    crashed worker could still land, and never retried for ever either."""
    h = Harness()
    key = await h.executing()
    h.connector.crash_in_apply = "before_write"
    with pytest.raises(SimulatedCrash):
        await h.executor("exec-1").execute(key)
    h.connector.verify_error = ForbiddenError(reason="read_denied")

    early = await h.executor("exec-1").execute(key)
    assert (early.outcome, early.reason) == ("deferred", "read_denied")
    h.clock.advance(DEFAULT_LEASE + timedelta(minutes=1))
    late = await h.executor("exec-2").execute(key)

    assert (late.outcome, late.reason) == ("failed", APPLY_NOT_OBSERVED)
    assert (await record(h, key)).details["operator_attention"] is True
    assert h.connector.count("apply") == 1


async def test_a_legacy_attempt_count_does_not_use_up_the_budget() -> None:
    h = Harness()
    key = await h.executing()
    stored = await h.current(key)
    assert stored.etag is not None
    old = ExecutionRecord(phase="rechecked", attempts=50_000)
    await h.store.replace(stored.model_copy(update={"execution": old}), if_match=stored.etag)
    h.connector.dry_run_error = OUTAGE

    assert [r.outcome for r in await make_worker(h).run_once()] == ["deferred"]
    assert (await record(h, key)).details["transient_failures"] == 1


class Buggy(CountingConnector):
    """Returns something that is not a dry-run result, so the executor itself trips."""

    async def dry_run(self, request: WriteRequest) -> DryRunResult:
        self.calls.append("dry_run")
        return None  # type: ignore[return-value]


async def test_an_unexpected_exception_is_bounded_too() -> None:
    h = Harness(connector=Buggy())
    key = await h.executing()

    reports = await drain(h, make_worker(h), passes=10)

    assert [r.reason for r in reports] == [EXECUTOR_ERROR] * 3 + [RETRY_BUDGET_EXHAUSTED]
    assert (await h.current(key)).state == "failed"
    assert h.connector.count("apply") == 0


async def test_the_emergency_disable_is_never_counted_and_never_a_hot_loop() -> None:
    h = Harness()
    key = await h.executing()
    await h.control.set(
        CUSTOMER, disabled=True, reason="incident_response", changed_by="p-admin01", now=h.clock()
    )
    worker = make_worker(h)
    passes = 0
    for _ in range(600):
        passes += len(await worker.run_once())
        h.clock.advance(timedelta(seconds=1))
    assert passes < 30  # ten minutes of polling once a second
    assert (await record(h, key)).attempts == 0

    await h.control.set(
        CUSTOMER, disabled=False, reason=None, changed_by="p-admin01", now=h.clock()
    )
    h.clock.advance(MAX_LOCAL_PAUSE)
    assert [r.outcome for r in await worker.run_once()] == ["succeeded"]


async def test_waiting_intents_do_not_starve_the_ones_behind_them() -> None:
    h = Harness()
    for number in range(3):
        await h.executing(draft_request(key=f"idem-executor-wait-{number}"))
        h.clock.advance(timedelta(seconds=1))
    worker = ActionExecutorWorker(
        h.executor(retry_policy=BUDGET), h.store, batch_limit=2, clock=h.clock
    )
    h.connector.dry_run_error = OUTAGE
    assert [r.outcome for r in await worker.run_once()] == ["deferred", "deferred"]
    h.connector.dry_run_error = None

    assert [r.outcome for r in await worker.run_once()] == ["succeeded"]


class SlowApply(CountingConnector):
    """``apply`` yields, so a second worker runs while the first is inside it."""

    async def apply(self, request: WriteRequest) -> ApplyResult:
        for _ in range(20):
            await asyncio.sleep(0)
        return await super().apply(request)


@pytest.mark.parametrize("second", ["exec-2", "exec-1"])
async def test_two_workers_never_both_apply_an_intent(second: str) -> None:
    """Also when both replicas were given the same worker id: the ETag decides, not the name."""
    h = Harness(connector=SlowApply())
    key = await h.executing()

    await asyncio.gather(make_worker(h).run_once(), make_worker(h, second).run_once())
    h.clock.advance(DEFAULT_LEASE + timedelta(minutes=1))
    await make_worker(h, "exec-3").run_once()

    assert h.connector.count("apply") == 1
    assert (await h.current(key)).state == "succeeded"


async def test_losing_the_claim_during_the_recheck_leaves_the_new_owner_alone() -> None:
    h = Harness()
    key = await h.executing()
    real = h.service.recheck_execution

    async def stolen(*args: object, **kwargs: object) -> object:
        h.clock.advance(DEFAULT_LEASE + timedelta(minutes=1))
        await h.service.begin_execution(key, worker_id="exec-2", now=h.clock())
        return await real(*args, **kwargs)  # type: ignore[arg-type]

    h.service.recheck_execution = stolen  # type: ignore[method-assign, assignment]
    report = await h.executor("exec-1").execute(key)

    assert (report.outcome, report.reason) == ("skipped", LEASE_LOST)
    assert (await record(h, key)).lease_owner == "exec-2"
    assert h.connector.calls == []


async def test_a_crash_after_the_retry_was_recorded_still_resumes() -> None:
    h = Harness()
    key = await h.executing()
    h.store.crash_when = phase_is("dry_run_done")
    with pytest.raises(SimulatedCrash):
        await h.executor("exec-1", retry_policy=BUDGET).execute(key)
    assert (await h.executor("exec-1", retry_policy=BUDGET).execute(key)).outcome == "succeeded"


@pytest.mark.parametrize("value", [None, 5, "soon", "2026-10-20T12:00:00"])
async def test_an_unusable_retry_time_never_parks_an_intent(value: object) -> None:
    h = Harness()
    stored = await h.current(await h.executing())
    execution = ExecutionRecord(details={"retry_at": value})
    assert retry_not_before(stored.model_copy(update={"execution": execution})) is None


def test_the_default_budget_is_bounded_to_about_an_hour() -> None:
    policy = DEFAULT_RETRY_POLICY
    total = sum(policy.delay_ceiling(i) for i in range(policy.max_attempts - 1))
    assert 20 * 60 < total < 60 * 60
