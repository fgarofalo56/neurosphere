"""Connector runner scheduling: intervals, jitter, backoff, isolation, statuses (PRP-117 item 2)."""

from __future__ import annotations

import asyncio
import logging

import pytest
from neurosphere_connector import CoverageReport, RunContext, RunResult
from neurosphere_core.errors import (
    CapabilityUnavailableError,
    DependencyTransientError,
    ForbiddenError,
    RateLimitedError,
)
from neurosphere_workers.connector_runner import RunnerSettings

from .connector_runner_support import CUSTOMER, World, make_config, make_descriptor, run_once


async def _status(world: World, config_id: str = "cfg-a"):  # type: ignore[no-untyped-def]
    return await world.statuses.get(CUSTOMER, config_id)


async def test_no_configs_idles_with_one_info_log(caplog: pytest.LogCaptureFixture) -> None:
    world = World()
    runner = world.runner([make_descriptor()], [])
    with caplog.at_level(logging.INFO, logger="neurosphere.workers.connector_runner"):
        await run_once(runner)
        await run_once(runner)
    idle = [r for r in caplog.records if getattr(r, "event", "") == "worker.connector_runner_idle"]
    assert len(idle) == 1
    assert list(await world.statuses.list(CUSTOMER)) == []


async def test_collect_runs_once_per_interval() -> None:
    calls: list[int] = []

    async def collect(_ctx: RunContext) -> RunResult:
        calls.append(1)
        return RunResult(coverage=CoverageReport(expected_sources=4, answered_sources=4))

    world = World()
    runner = world.runner([make_descriptor(collect=collect)], [make_config()])
    await run_once(runner)
    assert len(calls) == 1
    await run_once(runner)
    world.clock.advance(299)
    await run_once(runner)
    assert len(calls) == 1
    world.clock.advance(1)
    await run_once(runner)
    assert len(calls) == 2
    status = await _status(world)
    assert status is not None
    assert (status.state, status.coverage_expected, status.coverage_answered) == ("healthy", 4, 4)
    assert status.last_success_at is not None
    assert status.freshness_lag_ms is None  # unknown stays null, never 0


async def test_interval_setting_is_bounded_below_by_descriptor_minimum() -> None:
    calls: list[int] = []

    async def collect(_ctx: RunContext) -> RunResult:
        calls.append(1)
        return RunResult()

    world = World()
    cfg = make_config(settings={"interval_seconds": 5})
    runner = world.runner([make_descriptor(collect=collect, min_interval=60)], [cfg])
    await run_once(runner)
    world.clock.advance(30)
    await run_once(runner)
    assert len(calls) == 1
    world.clock.advance(30)
    await run_once(runner)
    assert len(calls) == 2


async def test_jitter_is_bounded_by_the_percentage() -> None:
    world = World()
    runner = world.runner(
        [make_descriptor()],
        [make_config()],
        settings=RunnerSettings(jitter_percent=10),
    )
    runner._schedule._rng = lambda: 1.0  # worst case jitter
    await run_once(runner)
    due = runner._schedule.next_due("cfg-a")
    assert due is not None
    assert (due - world.clock.current).total_seconds() == pytest.approx(330)


async def test_not_built_never_calls_the_vendor_and_unknown_kind_is_recorded() -> None:
    called: list[str] = []

    async def collect(_ctx: RunContext) -> RunResult:
        called.append("vendor")
        return RunResult()

    world = World()
    configs = [
        make_config("cursor", "cfg-nb"),
        make_config("purview", "cfg-missing"),
        make_config("m365_copilot", "cfg-ok"),
    ]
    runner = world.runner(
        [
            make_descriptor("cursor", collect, status="not_built"),
            make_descriptor("m365_copilot", collect),
        ],
        configs,
    )
    await run_once(runner)
    assert called == ["vendor"]  # only the built connector
    nb = await _status(world, "cfg-nb")
    assert nb is not None and nb.state == "not_built" and nb.reason == "not_built"
    assert nb.not_built_reason == "Not built yet: scheduled in PRP-1."
    missing = await _status(world, "cfg-missing")
    assert missing is not None and missing.reason == "connector_not_installed"
    ok = await _status(world, "cfg-ok")
    assert ok is not None and ok.state == "healthy"


async def test_unsupported_cloud_is_skipped_and_never_rerouted() -> None:
    called: list[str] = []

    async def collect(_ctx: RunContext) -> RunResult:
        called.append("vendor")
        return RunResult()

    world = World()
    runner = world.runner(
        [make_descriptor(collect=collect, clouds=("government",))], [make_config()]
    )
    await run_once(runner)
    assert called == []
    status = await _status(world)
    assert status is not None
    assert (status.state, status.reason) == ("idle", "connector_cloud_unsupported")


async def test_write_mode_is_never_scheduled_but_has_a_status() -> None:
    called: list[str] = []

    async def collect(_ctx: RunContext) -> RunResult:
        called.append("run")
        return RunResult()

    world = World()
    runner = world.runner(
        [make_descriptor("github_issues", collect, mode="write")], [make_config("github_issues")]
    )
    await run_once(runner)
    assert called == []
    status = await _status(world)
    assert status is not None and status.state == "idle"
    assert status.reason == "write_connector_not_scheduled"


async def test_shipped_kinds_and_otel_are_never_scheduled_here() -> None:
    called: list[str] = []

    async def collect(_ctx: RunContext) -> RunResult:
        called.append("run")
        return RunResult()

    world = World()
    runner = world.runner(
        [make_descriptor("gateway_poll", collect), make_descriptor("otel", collect)],
        [make_config("gateway_poll", "g"), make_config("otel", "o"), make_config(enabled=False)],
    )
    await run_once(runner)
    assert called == []
    assert list(await world.statuses.list(CUSTOMER)) == []


async def test_failure_backs_off_that_config_only() -> None:
    async def boom(_ctx: RunContext) -> RunResult:
        raise ForbiddenError("nope", reason="vendor_denied")

    async def ok(_ctx: RunContext) -> RunResult:
        return RunResult()

    world = World()
    runner = world.runner(
        [
            make_descriptor("m365_copilot", boom, min_interval=1, default_interval=1),
            make_descriptor("cursor", ok, min_interval=1, default_interval=1),
        ],
        [make_config("m365_copilot", "cfg-bad"), make_config("cursor", "cfg-good")],
    )
    await run_once(runner)
    bad = await _status(world, "cfg-bad")
    assert bad is not None and (bad.state, bad.reason) == ("failing", "vendor_denied")
    assert runner._schedule.failures("cfg-bad") == 1
    assert (runner._schedule.next_due("cfg-bad") - world.clock.current).total_seconds() == 30  # type: ignore[operator]
    assert (runner._schedule.next_due("cfg-good") - world.clock.current).total_seconds() == 1  # type: ignore[operator]
    world.clock.advance(1)
    await run_once(runner)  # good runs again, bad is still backing off
    assert runner._schedule.failures("cfg-bad") == 1
    world.clock.advance(29)
    await run_once(runner)
    assert runner._schedule.failures("cfg-bad") == 2
    assert (runner._schedule.next_due("cfg-bad") - world.clock.current).total_seconds() == 60  # type: ignore[operator]


async def test_soft_failures_degrade_then_fail_after_three() -> None:
    async def flaky(_ctx: RunContext) -> RunResult:
        raise RuntimeError("anything")

    world = World()
    runner = world.runner(
        [make_descriptor(collect=flaky, min_interval=1, default_interval=1)], [make_config()]
    )
    states = []
    for _ in range(3):
        await run_once(runner)
        status = await _status(world)
        assert status is not None
        states.append((status.state, status.reason))
        world.clock.advance(3600)
    assert states == [
        ("degraded", "connector_error"),
        ("degraded", "connector_error"),
        ("failing", "connector_error"),
    ]


async def test_rate_limit_is_recorded_and_backs_off() -> None:
    async def limited(_ctx: RunContext) -> RunResult:
        raise RateLimitedError(30)

    world = World()
    runner = world.runner([make_descriptor(collect=limited)], [make_config()])
    await run_once(runner)
    status = await _status(world)
    assert status is not None and (status.state, status.reason) == ("rate_limited", "rate_limited")
    assert runner._schedule.failures("cfg-a") == 1


async def test_rate_limited_result_reason_is_a_state() -> None:
    async def limited(_ctx: RunContext) -> RunResult:
        return RunResult(reason="rate_limited")

    world = World()
    runner = world.runner([make_descriptor(collect=limited)], [make_config()])
    await run_once(runner)
    status = await _status(world)
    assert status is not None and status.state == "rate_limited"


async def test_partial_coverage_is_degraded() -> None:
    async def partial(_ctx: RunContext) -> RunResult:
        return RunResult(coverage=CoverageReport(expected_sources=5, answered_sources=3))

    world = World()
    runner = world.runner([make_descriptor(collect=partial)], [make_config()])
    await run_once(runner)
    status = await _status(world)
    assert status is not None and status.state == "degraded"
    assert (status.coverage_expected, status.coverage_answered) == (5, 3)


async def test_timeout_is_a_reason_code_and_other_configs_still_run() -> None:
    gate = asyncio.Event()

    async def hang(_ctx: RunContext) -> RunResult:
        await gate.wait()
        return RunResult()

    async def ok(_ctx: RunContext) -> RunResult:
        return RunResult()

    world = World()
    runner = world.runner(
        [make_descriptor("m365_copilot", hang), make_descriptor("cursor", ok)],
        [make_config("m365_copilot", "cfg-slow"), make_config("cursor", "cfg-fast")],
        settings=RunnerSettings(jitter_percent=0, run_timeout_seconds=0.05),
    )
    await run_once(runner)
    slow = await _status(world, "cfg-slow")
    fast = await _status(world, "cfg-fast")
    assert slow is not None and slow.reason == "connector_run_timeout"
    assert fast is not None and fast.state == "healthy"


async def test_one_slow_config_does_not_delay_another() -> None:
    gate = asyncio.Event()

    async def hang(_ctx: RunContext) -> RunResult:
        await gate.wait()
        return RunResult()

    async def ok(_ctx: RunContext) -> RunResult:
        return RunResult()

    world = World()
    runner = world.runner(
        [make_descriptor("m365_copilot", hang), make_descriptor("cursor", ok)],
        [make_config("m365_copilot", "cfg-slow"), make_config("cursor", "cfg-fast")],
        settings=RunnerSettings(jitter_percent=0, run_timeout_seconds=60),
    )
    await runner.tick()
    for _ in range(50):
        await asyncio.sleep(0)
        if runner.in_flight == 1:
            break
    assert await _status(world, "cfg-fast") is not None
    assert runner.in_flight == 1  # the slow one is still running
    gate.set()
    await runner.drain()
    assert (await _status(world, "cfg-slow")) is not None


async def test_max_concurrency_is_respected() -> None:
    running = 0
    peak = 0
    gate = asyncio.Event()

    async def collect(_ctx: RunContext) -> RunResult:
        nonlocal running, peak
        running += 1
        peak = max(peak, running)
        await gate.wait()
        running -= 1
        return RunResult()

    world = World()
    kinds = ["m365_copilot", "cursor", "purview"]
    runner = world.runner(
        [make_descriptor(k, collect) for k in kinds],
        [make_config(k, f"cfg-{k}") for k in kinds],
        settings=RunnerSettings(jitter_percent=0, max_concurrency=2),
    )
    await runner.tick()
    for _ in range(30):
        await asyncio.sleep(0)
    assert peak == 2
    gate.set()
    await runner.drain()
    assert len(await world.statuses.list(CUSTOMER)) == 3


async def test_configs_of_another_cloud_or_customer_prefix_are_ignored() -> None:
    called: list[str] = []

    async def collect(_ctx: RunContext) -> RunResult:
        called.append("run")
        return RunResult()

    world = World()
    foreign = make_config(domain_ids=["commercial:other:neurosphere:domain:x"])
    runner = world.runner([make_descriptor(collect=collect)], [foreign])
    await run_once(runner)
    assert called == []


async def test_an_unavailable_dependency_is_retried_on_the_backoff_not_the_interval() -> None:
    calls: list[int] = []

    async def collect(_ctx: RunContext) -> RunResult:
        calls.append(1)
        raise DependencyTransientError("down", reason="policy_store_unavailable")

    world = World()
    cfg = make_config(settings={"interval_seconds": 21600})
    descriptor = make_descriptor(collect=collect)
    settings = RunnerSettings(jitter_percent=0)
    runner = world.runner([descriptor], [cfg], settings=settings)
    await run_once(runner)
    assert len(calls) == 1
    world.clock.advance(29)
    await run_once(runner)
    assert len(calls) == 1
    world.clock.advance(1)
    await run_once(runner)
    assert len(calls) == 2
    # A restarted replica reads the same short wait from the stored status, not the interval.
    restarted = world.runner([descriptor], [cfg], settings=settings)
    world.clock.advance(59)
    await run_once(restarted)
    assert len(calls) == 2
    world.clock.advance(1)
    await run_once(restarted)
    assert len(calls) == 3
    for step in (120, 240, 480):
        world.clock.advance(step)
        await run_once(restarted)
    assert len(calls) == 6
    # The retries are bounded: the sixth failure waits the interval.
    world.clock.advance(21599)
    await run_once(restarted)
    assert len(calls) == 6
    world.clock.advance(1)
    await run_once(restarted)
    assert len(calls) == 7


@pytest.mark.parametrize(
    ("reason", "short"),
    [
        ("revocation_unavailable", True),
        ("dependency_transient", True),
        ("connector_unreachable", True),
        ("connector_credential_unavailable", False),
        ("connector_salt_unavailable", False),
        ("capability_unavailable", False),
        ("connector_error", False),
        ("rate_limited", False),
        (None, False),
    ],
)
def test_only_dependency_failures_get_the_short_retry(reason: str | None, short: bool) -> None:
    schedule = World().runner([make_descriptor()], [])._schedule
    assert schedule.failure_wait(1, 21600, reason) == (30.0 if short else 21600.0)


async def test_a_non_retryable_error_named_unavailable_waits_the_interval() -> None:
    calls: list[int] = []

    async def collect(_ctx: RunContext) -> RunResult:
        calls.append(1)
        raise CapabilityUnavailableError("feature_unavailable")

    world = World()
    cfg = make_config(settings={"interval_seconds": 21600})
    descriptor = make_descriptor(collect=collect)
    runner = world.runner([descriptor], [cfg])
    for expected in range(1, 5):
        await run_once(runner)
        assert len(calls) == expected
        # Neither this runner nor a restarted one, which reads the stored status, runs it early.
        world.clock.advance(21599)
        await run_once(runner)
        await run_once(world.runner([descriptor], [cfg]))
        assert len(calls) == expected
        world.clock.advance(1)
    status = await _status(world)
    assert status is not None and status.reason == "feature_unavailable"
