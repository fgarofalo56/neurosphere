"""Offline tests of the probe and harness logic against fakes with controlled delays.

A simulated clock makes every latency exact: no real sleeping, no network, no locust.
"""

from __future__ import annotations

import asyncio
import heapq
import itertools
import json
from collections.abc import Awaitable, Callable
from typing import Any

import pytest

from .harness import HarnessConfig, run_harness
from .probe import (
    CLOUDEVENT_CONTENT_TYPE,
    POINT_CATALOG,
    POINT_MAP,
    ProbeConfig,
    ProbeSample,
    ProbeTarget,
    WebSocketMapFeed,
    new_external_agent_id,
    p95_with_never_arrived,
    percentile,
    run_probe,
    summarize,
)

TARGET = ProbeTarget(
    cloud="commercial",
    customer_id="load-abc",
    source_id="probe-src",
    domain_id="commercial:synthco:sandbox:domain:dom-001",
    producer_id="probe-producer",
)


class SimClock:
    """Virtual time: ``sleep`` parks the caller until :func:`drive` advances to its wake time."""

    def __init__(self) -> None:
        self.t = 0.0
        self._waiters: list[tuple[float, int, asyncio.Future[None]]] = []
        self._order = itertools.count()

    def now(self) -> float:
        return self.t

    async def sleep(self, seconds: float) -> None:
        future: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        heapq.heappush(self._waiters, (self.t + max(0.0, seconds), next(self._order), future))
        await future

    async def drive(self, main: Awaitable[Any]) -> Any:
        task = asyncio.ensure_future(main)
        while not task.done():
            for _ in range(25):
                await asyncio.sleep(0)
            if task.done():
                break
            if not self._waiters:
                continue
            wake, _, future = heapq.heappop(self._waiters)
            self.t = max(self.t, wake)
            if not future.done():
                future.set_result(None)
        return task.result()


class FakePoster:
    def __init__(self, status: int = 202, error: Exception | None = None) -> None:
        self.status = status
        self.error = error
        self.bodies: list[bytes] = []
        self.content_types: list[str] = []

    async def post(self, body: bytes, content_type: str) -> int:
        self.bodies.append(body)
        self.content_types.append(content_type)
        if self.error is not None:
            raise self.error
        return self.status


class FakeCatalog:
    """Entity becomes visible ``delay`` seconds after the first read of it (== post time)."""

    def __init__(
        self, clock: SimClock, delay: float | Callable[[str], float | None] | None
    ) -> None:
        self._clock = clock
        self._delay = delay
        self._first_read: dict[str, float] = {}
        self.reads = 0
        self.fail_first = 0

    async def entity_visible(self, entity_id: str) -> bool:
        self.reads += 1
        if self.fail_first > 0:
            self.fail_first -= 1
            raise ConnectionError("transient")
        self._first_read.setdefault(entity_id, self._clock.now())
        delay = self._delay(entity_id) if callable(self._delay) else self._delay
        if delay is None:
            return False
        return self._clock.now() - self._first_read[entity_id] >= delay


class FakeFeed:
    """``first_seen`` is the post time plus a fixed delay, known only once the clock passes it."""

    def __init__(self, clock: SimClock, delay: float | None) -> None:
        self._clock = clock
        self._delay = delay
        self._posted_at: dict[str, float] = {}

    def mark_posted(self, agent_id: str) -> None:
        self._posted_at.setdefault(agent_id, self._clock.now())

    def first_seen(self, agent_id: str) -> float | None:
        self.mark_posted(agent_id)  # the first poll happens right after the post
        if self._delay is None:
            return None
        seen = self._posted_at[agent_id] + self._delay
        return seen if self._clock.now() >= seen else None


def _run_one(
    clock: SimClock,
    catalog_delay: float | None,
    map_delay: float | None,
    *,
    poster: FakePoster | None = None,
    config: ProbeConfig | None = None,
) -> ProbeSample:
    cfg = config or ProbeConfig(
        timeout_seconds=10.0, catalog_poll_seconds=0.5, map_poll_seconds=0.125
    )
    coro = run_probe(
        TARGET,
        "probe-x-00001-deadbeef",
        poster=poster or FakePoster(),
        catalog=FakeCatalog(clock, catalog_delay),
        feed=FakeFeed(clock, map_delay),
        clock=clock,
        config=cfg,
    )
    return asyncio.run(clock.drive(coro))


# -- percentiles --------------------------------------------------------------------------------


def test_percentile_is_nearest_rank_and_exact() -> None:
    values = [float(i) for i in range(1, 101)]  # 1..100
    assert percentile(values, 50) == 50.0
    assert percentile(values, 95) == 95.0
    assert percentile(values, 99) == 99.0
    assert percentile([3.0], 99) == 3.0
    ten = [float(i) for i in range(1, 11)]
    assert percentile(ten, 95) == 10.0  # ceil(9.5) = 10
    assert percentile(ten, 50) == 5.0


def test_summarize_counts_never_arrived_apart_from_samples() -> None:
    stats = summarize([2.0, None, 1.0, 4.0, 3.0, None])
    assert (stats.samples, stats.never_arrived) == (4, 2)
    assert (stats.p50_seconds, stats.p95_seconds, stats.p99_seconds) == (2.0, 4.0, 4.0)
    assert stats.max_seconds == 4.0


def test_summarize_with_nothing_arrived_has_null_percentiles() -> None:
    stats = summarize([None, None])
    assert (stats.samples, stats.never_arrived) == (0, 2)
    assert stats.p50_seconds is None and stats.max_seconds is None
    assert summarize([]).never_arrived == 0


def test_lost_probes_count_as_infinitely_late_for_meets_target() -> None:
    assert p95_with_never_arrived([]) is None
    assert p95_with_never_arrived([1.0] * 19 + [None]) == 1.0  # rank 19 of 20
    assert p95_with_never_arrived([1.0] * 18 + [None, None]) == float("inf")  # rank 19 is lost


# -- one probe ----------------------------------------------------------------------------------


def test_probe_records_exact_latency_for_both_points() -> None:
    sample = _run_one(SimClock(), catalog_delay=1.5, map_delay=2.25)
    assert sample.post_status == 202
    assert sample.catalog_seconds == pytest.approx(1.5)
    assert sample.map_seconds == pytest.approx(2.25)
    assert sample.agent_id == "commercial:load-abc:probe-src:agent:probe-x-00001-deadbeef"


def test_points_are_independent_one_arrives_the_other_never() -> None:
    sample = _run_one(SimClock(), catalog_delay=1.0, map_delay=None)
    assert sample.catalog_seconds == pytest.approx(1.0)
    assert sample.map_seconds is None


def test_never_arrived_after_the_timeout_is_data_not_a_failure() -> None:
    clock = SimClock()
    sample = _run_one(clock, catalog_delay=None, map_delay=None)
    assert (sample.catalog_seconds, sample.map_seconds) == (None, None)
    assert clock.now() >= 10.0  # waited the whole timeout, then returned normally


def test_arrival_after_the_timeout_counts_as_never_arrived() -> None:
    sample = _run_one(SimClock(), catalog_delay=12.0, map_delay=11.0)
    assert (sample.catalog_seconds, sample.map_seconds) == (None, None)


def test_transient_catalog_errors_are_counted_and_polling_continues() -> None:
    clock = SimClock()
    catalog = FakeCatalog(clock, 1.0)
    catalog.fail_first = 2
    coro = run_probe(
        TARGET,
        "probe-y-00001-cafebabe",
        poster=FakePoster(),
        catalog=catalog,
        feed=FakeFeed(clock, 0.2),
        clock=clock,
        config=ProbeConfig(timeout_seconds=10.0, catalog_poll_seconds=0.5, map_poll_seconds=0.125),
    )
    sample = asyncio.run(clock.drive(coro))
    assert sample.catalog_errors == 2
    assert sample.catalog_seconds is not None


@pytest.mark.parametrize("status", [429, 503])
def test_rejected_post_is_recorded_and_not_observed(status: int) -> None:
    poster = FakePoster(status=status)
    clock = SimClock()
    sample = _run_one(clock, catalog_delay=0.1, map_delay=0.1, poster=poster)
    assert sample.post_status == status
    assert (sample.catalog_seconds, sample.map_seconds) == (None, None)
    assert clock.now() == 0.0  # did not wait for an event that was never accepted


def test_post_transport_error_is_recorded_not_raised() -> None:
    sample = _run_one(SimClock(), 0.1, 0.1, poster=FakePoster(error=TimeoutError("slow")))
    assert sample.post_status is None
    assert sample.post_error == "TimeoutError"


def test_marker_event_is_one_cloudevent_for_the_unique_agent() -> None:
    poster = FakePoster()
    _run_one(SimClock(), 0.1, 0.1, poster=poster)
    assert poster.content_types == [CLOUDEVENT_CONTENT_TYPE]
    doc = json.loads(poster.bodies[0])
    assert doc["type"] == "com.neurosphere.telemetry.v1"
    data = doc["data"]
    assert data["external_agent_id"] == "probe-x-00001-deadbeef"
    assert (data["customer_id"], data["source_id"], data["domain_id"]) == (
        "load-abc",
        "probe-src",
        "commercial:synthco:sandbox:domain:dom-001",
    )
    assert data["environment"] == "sandbox"


def test_external_agent_ids_are_unique_per_probe() -> None:
    ids = {new_external_agent_id("r1", 0) for _ in range(50)}
    assert len(ids) == 50  # same ordinal, still unique


# -- harness ------------------------------------------------------------------------------------


def _harness(
    clock: SimClock,
    config: HarnessConfig,
    catalog_delay: float | Callable[[str], float | None] | None,
    map_delay: float | None,
    background: Callable[[], Any] | None = None,
) -> Any:
    async def inline(fn: Callable[[], Any]) -> Any:
        return fn()

    return asyncio.run(
        clock.drive(
            run_harness(
                config,
                TARGET,
                poster=FakePoster(),
                catalog=FakeCatalog(clock, catalog_delay),
                feed=FakeFeed(clock, map_delay),
                clock=clock,
                background=background,
                to_thread=inline,
            )
        )
    )


def test_harness_runs_probes_at_a_fixed_rate_and_builds_valid_evidence() -> None:
    config = HarnessConfig(
        probes=10,
        rate_per_second=2.0,
        run_id="t1",
        environment_label="unit-test",
        probe=ProbeConfig(timeout_seconds=10.0, catalog_poll_seconds=0.5, map_poll_seconds=0.125),
    )
    calls: list[str] = []
    result = _harness(
        SimClock(), config, 1.0, 2.0, background=lambda: calls.append("load") or "done"
    )
    assert result.background_ran and calls == ["load"]
    assert len(result.samples) == 10
    assert len({s.agent_id for s in result.samples}) == 10
    doc = result.evidence(config)
    points = doc["observation_points"]
    assert points[POINT_CATALOG]["p95_seconds"] == pytest.approx(1.0)
    assert points[POINT_MAP]["p95_seconds"] == pytest.approx(2.0)
    assert points[POINT_MAP]["samples"] == 10 and points[POINT_MAP]["never_arrived"] == 0
    assert points[POINT_MAP]["meets_target"] is True


def test_slow_probes_are_recorded_as_data_with_meets_target_false() -> None:
    config = HarnessConfig(
        probes=4,
        rate_per_second=4.0,
        probe=ProbeConfig(timeout_seconds=30.0, catalog_poll_seconds=0.5, map_poll_seconds=0.5),
    )
    result = _harness(SimClock(), config, 7.0, 8.0)
    points = result.evidence(config)["observation_points"]
    assert points[POINT_MAP]["p95_seconds"] == pytest.approx(8.0)
    assert points[POINT_MAP]["meets_target"] is False  # slow is data, the run still completes


def test_harness_counts_never_arrived_per_point() -> None:
    config = HarnessConfig(
        probes=5,
        rate_per_second=5.0,
        probe=ProbeConfig(timeout_seconds=3.0, catalog_poll_seconds=0.5, map_poll_seconds=0.5),
    )
    result = _harness(SimClock(), config, 1.0, None)
    points = result.evidence(config)["observation_points"]
    assert points[POINT_CATALOG]["samples"] == 5
    assert points[POINT_MAP]["samples"] == 0 and points[POINT_MAP]["never_arrived"] == 5
    assert points[POINT_MAP]["meets_target"] is False


def test_capture_on_is_only_recorded() -> None:
    config = HarnessConfig(
        probes=1,
        rate_per_second=1.0,
        capture_on=True,
        probe=ProbeConfig(timeout_seconds=5.0, catalog_poll_seconds=0.5, map_poll_seconds=0.5),
    )
    doc = _harness(SimClock(), config, 0.5, 0.5).evidence(config)
    assert doc["probe"]["capture_on"] is True


def test_harness_rejects_a_non_positive_rate() -> None:
    config = HarnessConfig(rate_per_second=0.0)
    with pytest.raises(ValueError):
        _harness(SimClock(), config, 1.0, 1.0)


# -- websocket feed message handling (no socket) ------------------------------------------------


def test_feed_records_first_agent_node_of_the_subscribed_domain_only() -> None:
    clock = SimClock()
    feed = WebSocketMapFeed("ws://127.0.0.1:1", "token-not-used", "dom-0000", clock=clock)
    clock.t = 3.0
    feed.observe(
        {"type": "delta", "domain_id": "dom-other", "nodes": [{"kind": "agent", "id": "a"}]}
    )
    feed.observe({"type": "pong"})
    feed.observe(
        {
            "type": "delta",
            "domain_id": "dom-0000",
            "nodes": [
                {"kind": "cluster", "id": "dom-0000"},
                {"kind": "agent", "id": "agent-1"},
            ],
        }
    )
    clock.t = 9.0
    feed.observe(
        {"type": "delta", "domain_id": "dom-0000", "nodes": [{"kind": "agent", "id": "agent-1"}]}
    )
    assert feed.first_seen("agent-1") == 3.0  # first sight wins
    assert feed.first_seen("a") is None
    assert feed.first_seen("dom-0000") is None
