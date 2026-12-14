"""Rework round of PRP-117 item 2: once per interval across replicas, resume watermark, rejected
events, binding reason, quiet start-up, config store outage and dropped configs."""

from __future__ import annotations

import importlib
import logging
import textwrap
from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from neurosphere_connector import RunContext, RunResult
from neurosphere_contracts.admin.v1.connector_config import ConnectorConfig
from neurosphere_core.errors import DependencyTransientError
from neurosphere_workers.connector_runner import BindingDiscovery, discover_bindings
from neurosphere_workers.connector_runner.sink_events import IngestPoster

from .connector_runner_support import CUSTOMER, T0, World, make_config, make_descriptor, run_once
from .test_runner_sinks import _event

LOGGER = "neurosphere.workers.connector_runner"
W1 = datetime(2026, 12, 10, 0, 0, tzinfo=UTC)
W2 = datetime(2026, 12, 11, 0, 0, tzinfo=UTC)


async def _status(world: World, config_id: str = "cfg-a"):  # type: ignore[no-untyped-def]
    return await world.statuses.get(CUSTOMER, config_id)


# -- 1. once per interval across replicas and restarts ----------------------------------------


async def test_two_runners_with_skewed_ticks_collect_once_per_interval() -> None:
    world = World()
    times: list[datetime] = []

    async def collect(_ctx: RunContext) -> RunResult:
        times.append(world.clock())
        return RunResult()

    descriptor, config = make_descriptor(collect=collect), make_config()
    a = world.runner([descriptor], [config], worker_id="a")
    b = world.runner([descriptor], [config], worker_id="b")
    for _ in range(81):  # 0 .. 1200 s, b ticks 7 s after a
        await run_once(a)
        world.clock.advance(7)
        await run_once(b)
        world.clock.advance(8)
    assert times == [T0 + timedelta(seconds=300 * n) for n in range(5)]


async def test_a_fresh_runner_on_an_existing_store_does_not_run_early() -> None:
    world = World()
    calls: list[int] = []
    fail = {"on": False}

    async def collect(_ctx: RunContext) -> RunResult:
        calls.append(1)
        if fail["on"]:
            raise DependencyTransientError(reason="vendor_down")
        return RunResult()

    descriptor, config = make_descriptor(collect=collect), make_config()
    await run_once(world.runner([descriptor], [config], worker_id="a"))
    world.clock.advance(10)
    await run_once(world.runner([descriptor], [config], worker_id="restarted"))
    assert len(calls) == 1
    world.clock.advance(290)
    await run_once(world.runner([descriptor], [config], worker_id="restarted-2"))
    assert len(calls) == 2
    # after a failure the stored failure count keeps a restarted runner waiting too
    fail["on"] = True
    world.clock.advance(300)
    await run_once(world.runner([descriptor], [config], worker_id="c"))
    assert len(calls) == 3
    world.clock.advance(100)
    await run_once(world.runner([descriptor], [config], worker_id="d"))
    assert len(calls) == 3


async def test_a_skipped_run_writes_nothing_and_releases_the_lease() -> None:
    world = World()
    descriptor, config = make_descriptor(), make_config()
    await run_once(world.runner([descriptor], [config], worker_id="a"))
    before = await _status(world)
    world.clock.advance(5)
    await run_once(world.runner([descriptor], [config], worker_id="b"))
    assert await _status(world) == before
    lease = await world.leases.acquire(
        CUSTOMER, "cfg-a", "c", now=world.clock(), ttl=timedelta(seconds=1)
    )
    assert lease is not None


# -- 2. a lost holder delays recovery by at most the lease lifetime ---------------------------


async def test_a_dead_holder_is_replaced_soon_after_its_lease_expires() -> None:
    world = World()
    calls: list[int] = []

    async def collect(_ctx: RunContext) -> RunResult:
        calls.append(1)
        return RunResult()

    dead = await world.leases.acquire(
        CUSTOMER, "cfg-a", "dead", now=world.clock(), ttl=timedelta(seconds=120)
    )
    assert dead is not None
    runner = world.runner([make_descriptor(collect=collect)], [make_config()], worker_id="b")
    await run_once(runner)
    assert calls == []
    world.clock.advance(60)
    await run_once(runner)
    assert calls == []
    world.clock.advance(61)  # past the 120 s lease, far below the 300 s interval
    await run_once(runner)
    assert len(calls) == 1


# -- 3. the resume watermark ------------------------------------------------------------------


async def test_resume_watermark_survives_failure_and_rate_limit() -> None:
    world = World()
    script: list[Any] = [
        RunResult(watermark=W1),
        DependencyTransientError(reason="vendor_down"),
        RunResult(reason="rate_limited"),
        RunResult(reason="rate_limited", watermark=W2),
        RunResult(),
    ]
    seen: list[datetime | None] = []

    async def collect(ctx: RunContext) -> RunResult:
        seen.append(ctx.since)
        step = script.pop(0)
        if isinstance(step, Exception):
            raise step
        return step

    runner = world.runner([make_descriptor(collect=collect)], [make_config()])
    for _ in range(5):
        await run_once(runner)
        world.clock.advance(3600)
    assert seen == [None, W1, W1, W1, W2]
    status = await _status(world)
    assert status is not None and status.resume_watermark == W2


async def test_static_status_carries_the_resume_watermark() -> None:
    world = World()

    async def collect(_ctx: RunContext) -> RunResult:
        return RunResult(watermark=W1)

    config = make_config()
    await run_once(world.runner([make_descriptor(collect=collect)], [config]))
    await run_once(world.runner([make_descriptor(kind="m365_copilot", mode="write")], [config]))
    status = await _status(world)
    assert status is not None and status.reason == "write_connector_not_scheduled"
    assert status.resume_watermark == W1


# -- 4. rejected and unflushed events ---------------------------------------------------------


async def test_ingest_poster_returns_the_accepted_count() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(202, json={"accepted": 1, "rejected": [{"event_id": "e2"}]})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    poster = IngestPoster(
        client,
        base_url="https://ingest.example.test",
        producer_id="p",
        secret="s",  # noqa: S106
    )
    assert await poster.post([{"id": "e1"}, {"id": "e2"}]) == 1
    await client.aclose()


class _Poster:
    def __init__(self, reject: int = 0, fail: bool = False) -> None:
        self.reject, self.fail = reject, fail

    async def post(self, events: Sequence[Mapping[str, Any]]) -> int:
        if self.fail:
            raise DependencyTransientError(reason="ingest_failed")
        return max(len(events) - self.reject, 0)


def _event_world(poster: _Poster) -> tuple[World, Any]:
    world = World()
    world.reader.values["https://vault-demo.vault.azure.net/secrets/producer-key"] = "fake-secret"
    base = world.ports

    def ports() -> Any:
        return replace(base(), poster_factory=lambda _producer, _secret: poster)

    world.ports = ports  # type: ignore[method-assign]
    config = make_config(
        settings={
            "producer_vault_uri": "https://vault-demo.vault.azure.net/secrets/producer-key",
            "producer_id": "producer-1",
        }
    )
    return world, config


async def test_rejected_events_degrade_the_run_and_advance_the_watermark(
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def collect(ctx: RunContext) -> RunResult:
        await ctx.events.emit(_event(1))
        await ctx.events.emit(_event(2))
        return RunResult(watermark=W1)

    world, config = _event_world(_Poster(reject=1))
    runner = world.runner([make_descriptor(collect=collect, emits_events=True)], [config])
    with caplog.at_level(logging.INFO, logger=LOGGER):
        await run_once(runner)
    status = await _status(world)
    assert status is not None
    assert (status.state, status.reason) == ("degraded", "events_rejected")
    assert status.resume_watermark == W1  # a permanent refusal is not re-sent forever
    lines = [r for r in caplog.records if getattr(r, "event", "") == "worker.connector_events"]
    assert len(lines) == 1
    assert (lines[0].accepted, lines[0].rejected) == (1, 1)  # type: ignore[attr-defined]


async def test_the_watermark_does_not_advance_when_the_flush_fails() -> None:
    script = [RunResult(watermark=W1), RunResult(watermark=W2)]

    async def collect(ctx: RunContext) -> RunResult:
        await ctx.events.emit(_event(1))
        return script.pop(0)

    poster = _Poster()
    world, config = _event_world(poster)
    runner = world.runner([make_descriptor(collect=collect, emits_events=True)], [config])
    await run_once(runner)
    poster.fail = True
    world.clock.advance(3600)
    await run_once(runner)
    status = await _status(world)
    assert status is not None and status.state != "healthy"
    assert status.resume_watermark == W1


# -- 6. a broken binding is not healthy -------------------------------------------------------


async def test_an_unusable_binding_makes_a_healthy_run_degraded() -> None:
    world = World()
    bindings = BindingDiscovery(found={}, unavailable={"m365_copilot": "binding_unavailable"})
    runner = world.runner([make_descriptor()], [make_config()], bindings=bindings)
    await run_once(runner)
    status = await _status(world)
    assert status is not None
    assert (status.state, status.reason) == ("degraded", "binding_unavailable")
    assert status.last_success_at is not None


async def test_a_more_specific_reason_beats_the_binding_reason() -> None:
    async def collect(_ctx: RunContext) -> RunResult:
        return RunResult(reason="vendor_partial")

    world = World()
    bindings = BindingDiscovery(found={}, unavailable={"m365_copilot": "binding_unavailable"})
    runner = world.runner([make_descriptor(collect=collect)], [make_config()], bindings=bindings)
    await run_once(runner)
    status = await _status(world)
    assert status is not None and status.reason == "vendor_partial"


# -- 7. quiet start-up ------------------------------------------------------------------------


def test_missing_binding_modules_are_quiet(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        found = discover_bindings()
    assert found.unavailable["purview"] == "binding_unavailable"
    assert [r for r in caplog.records if r.levelno >= logging.WARNING] == []


def test_a_broken_binding_import_still_warns(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    (tmp_path / "demo_broken_dep.py").write_text(
        "import no_such_dependency_xyz\n", encoding="utf-8"
    )
    info = tmp_path / "demo_broken_dep-0.0.0.dist-info"
    info.mkdir()
    (info / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: demo_broken_dep\nVersion: 0.0.0\n", "utf-8"
    )
    (info / "entry_points.txt").write_text(
        textwrap.dedent(
            """\
            [neurosphere.connector_bindings]
            m365_copilot = demo_broken_dep:BINDING
            """
        ),
        encoding="utf-8",
    )
    monkeypatch.syspath_prepend(str(tmp_path))
    importlib.invalidate_caches()
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        found = discover_bindings()
    assert found.unavailable["m365_copilot"] == "binding_unavailable"
    warned = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert [getattr(r, "connector_kind", None) for r in warned] == ["m365_copilot"]


# -- 8. a config store outage is not "idle" ---------------------------------------------------


async def test_a_store_outage_is_not_logged_as_idle_and_is_rate_limited(
    caplog: pytest.LogCaptureFixture,
) -> None:
    world = World()
    state = {"down": True}

    async def source() -> Sequence[ConnectorConfig]:
        if state["down"]:
            raise RuntimeError("boom https://secret.example.test/x")
        return [make_config()]

    runner = world.runner([make_descriptor()], [], source=source)
    with caplog.at_level(logging.INFO, logger=LOGGER):
        for _ in range(5):
            await run_once(runner)
            world.clock.advance(15)
        events = [getattr(r, "event", "") for r in caplog.records]
        assert "worker.connector_runner_idle" not in events
        assert events.count("worker.connector_runner_store") == 1
        world.clock.advance(600)
        await run_once(runner)
        assert [getattr(r, "event", "") for r in caplog.records].count(
            "worker.connector_runner_store"
        ) == 2
    assert "secret.example.test" not in caplog.text
    state["down"] = False
    await run_once(runner)
    assert await _status(world) is not None


# -- 9. configs outside the deployment are logged ---------------------------------------------


async def test_a_config_outside_the_deployment_is_logged_with_a_reason(
    caplog: pytest.LogCaptureFixture,
) -> None:
    world = World()
    foreign = make_config(domain_ids=["commercial:other:neurosphere:domain:x"])
    runner = world.runner([make_descriptor()], [foreign])
    with caplog.at_level(logging.INFO, logger=LOGGER):
        await run_once(runner)
        await run_once(runner)
    rows = [r for r in caplog.records if getattr(r, "reason", "") == "config_outside_deployment"]
    assert len(rows) == 1
    assert (rows[0].connector_kind, rows[0].config_id) == ("m365_copilot", "cfg-a")  # type: ignore[attr-defined]
