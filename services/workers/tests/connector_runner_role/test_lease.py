"""Per-config lease: exclusion, renewal, takeover and a lost lease (two runners, fake clock)."""

from __future__ import annotations

import asyncio
from datetime import timedelta

import pytest
from neurosphere_connector import CoverageReport, RunContext, RunResult
from neurosphere_contracts.estate.v1.usage_report import UsageReport
from neurosphere_core.admin.estate import LeaseLostError

from .connector_runner_support import (
    CUSTOMER,
    DOMAIN,
    GatedSleep,
    World,
    make_config,
    make_descriptor,
)


async def _settle() -> None:
    for _ in range(20):
        await asyncio.sleep(0)


def _report() -> UsageReport:
    return UsageReport.model_validate(
        {
            "schema_version": "1.0.0",
            "report_id": "r-1",
            "cloud": "commercial",
            "customer_id": CUSTOMER,
            "domain_id": DOMAIN,
            "source_system": "cursor",
            "connector_id": "cfg-a",
            "period_start": "2026-12-01T00:00:00Z",
            "period_end": "2026-12-02T00:00:00Z",
            "granularity": "day",
            "metrics": [],
            "per_user_available": False,
            "collected_at": "2026-12-02T01:00:00Z",
        }
    )


async def test_two_runners_never_run_the_same_config_concurrently() -> None:
    gate = asyncio.Event()
    # Concurrency seen inside collect, appended on every entry: [in flight at entry, ...].
    seen: list[int] = []
    running: list[int] = [0]

    async def collect(_ctx: RunContext) -> RunResult:
        running[0] += 1
        seen.append(running[0])
        await gate.wait()
        running[0] -= 1
        return RunResult()

    world = World()
    descriptor = make_descriptor(collect=collect)
    a = world.runner([descriptor], [make_config()], worker_id="runner-a")
    b = world.runner([descriptor], [make_config()], worker_id="runner-b")
    await a.tick()
    await _settle()
    await b.tick()
    await _settle()
    assert seen == [1], seen  # only one replica entered collect while the gate was shut
    gate.set()
    await a.drain()
    await b.drain()
    assert max(seen) == 1, seen
    status = await world.statuses.get(CUSTOMER, "cfg-a")
    assert status is not None and status.state == "healthy"


async def test_the_lease_is_renewed_while_a_run_is_in_flight() -> None:
    gate = asyncio.Event()

    async def collect(_ctx: RunContext) -> RunResult:
        await gate.wait()
        return RunResult()

    world = World()
    sleeper = GatedSleep()
    runner = world.runner([make_descriptor(collect=collect)], [make_config()], sleep=sleeper)
    await runner.tick()
    await _settle()
    first = world.leases._docs[(CUSTOMER, "cfg-a")]  # type: ignore[attr-defined]
    world.clock.advance(40)
    await sleeper.fire()
    renewed = world.leases._docs[(CUSTOMER, "cfg-a")]  # type: ignore[attr-defined]
    assert renewed.etag != first.etag
    assert renewed.expires_at > first.expires_at
    gate.set()
    await runner.drain()


async def test_a_lost_lease_stops_the_run_and_never_writes_over_the_new_holder() -> None:
    gate_a = asyncio.Event()
    finished_a: list[str] = []

    async def collect_a(ctx: RunContext) -> RunResult:
        await gate_a.wait()
        finished_a.append("a")
        await ctx.usage.emit(_report())
        return RunResult(coverage=CoverageReport(expected_sources=1, answered_sources=1))

    async def collect_b(_ctx: RunContext) -> RunResult:
        return RunResult(coverage=CoverageReport(expected_sources=7, answered_sources=7))

    world = World()
    sleeper_a = GatedSleep()
    a = world.runner(
        [make_descriptor(collect=collect_a)], [make_config()], worker_id="runner-a", sleep=sleeper_a
    )
    b = world.runner(
        [make_descriptor(collect=collect_b)],
        [make_config()],
        worker_id="runner-b",
        sleep=GatedSleep(),
    )
    await a.tick()
    await _settle()
    # Runner A stalls past the lease expiry; runner B takes over and completes.
    world.clock.advance(121)
    await b.tick()
    await b.drain()
    mine = await world.statuses.get(CUSTOMER, "cfg-a")
    assert mine is not None and mine.coverage_expected == 7
    # A wakes: its renewal is refused, the run is cancelled and A writes nothing.
    await sleeper_a.fire()
    await a.drain()
    assert finished_a == []
    after = await world.statuses.get(CUSTOMER, "cfg-a")
    assert after == mine
    assert await world.usage.get(CUSTOMER, "r-1") is None


async def test_an_uncooperative_run_that_outlives_its_lease_cannot_write() -> None:
    async def collect(ctx: RunContext) -> RunResult:
        world.clock.advance(500)  # never renewed: the lease expired while it ran
        return RunResult(coverage=CoverageReport(expected_sources=1, answered_sources=1))

    world = World()
    runner = world.runner([make_descriptor(collect=collect)], [make_config()])
    await runner.tick()
    await runner.drain()
    assert await world.statuses.get(CUSTOMER, "cfg-a") is None


async def test_usage_emit_after_local_expiry_is_refused() -> None:
    async def collect(ctx: RunContext) -> RunResult:
        world.clock.advance(500)
        await ctx.usage.emit(_report())
        return RunResult()

    world = World()
    runner = world.runner([make_descriptor(collect=collect)], [make_config()])
    await runner.tick()
    await runner.drain()
    assert await world.usage.get(CUSTOMER, "r-1") is None
    assert await world.statuses.get(CUSTOMER, "cfg-a") is None


async def test_store_fence_refuses_a_stale_writer_even_without_the_local_check() -> None:
    world = World()
    ttl = timedelta(seconds=120)
    lease_a = await world.leases.acquire(CUSTOMER, "cfg-a", "A", now=world.clock(), ttl=ttl)
    assert lease_a is not None
    world.clock.advance(200)
    assert await world.leases.acquire(CUSTOMER, "cfg-a", "B", now=world.clock(), ttl=ttl)
    with pytest.raises(LeaseLostError):
        await world.usage.put(_report(), lease=lease_a, now=world.clock())


async def test_a_finished_run_releases_the_lease_for_the_next_runner() -> None:
    calls: list[str] = []

    async def collect(_ctx: RunContext) -> RunResult:
        calls.append("run")
        return RunResult()

    world = World()
    descriptor = make_descriptor(collect=collect, min_interval=1, default_interval=1)
    a = world.runner([descriptor], [make_config()], worker_id="runner-a")
    b = world.runner([descriptor], [make_config()], worker_id="runner-b")
    await a.tick()
    await a.drain()
    world.clock.advance(1)  # the stored status says the next run is due after the interval
    await b.tick()
    await b.drain()
    assert calls == ["run", "run"]
