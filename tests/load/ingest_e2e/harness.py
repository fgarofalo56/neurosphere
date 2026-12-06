"""Run probes at a fixed low rate beside optional background load (PRP-84 item 4).

Plain Python: locust is never imported here (importing it gevent-monkeypatches the process and
breaks the shared asyncio pytest session). Background load is the existing isolated locust
subprocess, injected as a callable (``tests/load/profiles/runner.py::run_locust`` bound to a plan
by the item-5 runner) and executed in a worker thread so the probe schedule is not delayed.

Probes launch on a fixed schedule (``i / rate_per_second``) and run concurrently, so a slow probe
never delays the next one; every probe is independent and unique. ``HarnessConfig.capture_on``
is the hook for the capture-on profile (acceptance criterion 7): it is only recorded in the
evidence here, the shed-order measurement itself is not implemented in this item.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from .evidence import build_evidence
from .probe import (
    CatalogReader,
    Clock,
    EventPoster,
    MapFeed,
    ProbeConfig,
    ProbeSample,
    ProbeTarget,
    RealClock,
    new_external_agent_id,
    run_probe,
)

#: A blocking callable that runs the background load to completion; returns anything.
BackgroundLoad = Callable[[], Any]


@dataclass(frozen=True)
class HarnessConfig:
    probes: int = 20
    rate_per_second: float = 0.5
    run_id: str = "run"
    environment_label: str = "unlabelled"
    #: Capture-on profile hook (criterion 7): recorded in the evidence, not acted on here.
    capture_on: bool = False
    probe: ProbeConfig = field(default_factory=ProbeConfig)


@dataclass(frozen=True)
class HarnessResult:
    samples: list[ProbeSample]
    started_at: datetime
    finished_at: datetime
    background_ran: bool

    def evidence(
        self, config: HarnessConfig, *, extensions: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        return build_evidence(
            self.samples,
            environment_label=config.environment_label,
            rate_per_second=config.rate_per_second,
            timeout_seconds=config.probe.timeout_seconds,
            started_at=self.started_at,
            finished_at=self.finished_at,
            capture_on=config.capture_on,
            extensions=extensions,
        )


async def _launch(
    config: HarnessConfig,
    target: ProbeTarget,
    poster: EventPoster,
    catalog: CatalogReader,
    feed: MapFeed,
    clock: Clock,
) -> list[ProbeSample]:
    interval = 1.0 / config.rate_per_second
    started = clock.now()
    tasks: list[asyncio.Task[ProbeSample]] = []
    for i in range(config.probes):
        due = started + i * interval
        wait = due - clock.now()
        if wait > 0:
            await clock.sleep(wait)
        external = new_external_agent_id(config.run_id, i)
        tasks.append(
            asyncio.create_task(
                run_probe(
                    target,
                    external,
                    poster=poster,
                    catalog=catalog,
                    feed=feed,
                    clock=clock,
                    config=config.probe,
                    probe_id=f"{config.run_id}-{i:05d}",
                )
            )
        )
    return list(await asyncio.gather(*tasks))


async def run_harness(
    config: HarnessConfig,
    target: ProbeTarget,
    *,
    poster: EventPoster,
    catalog: CatalogReader,
    feed: MapFeed,
    clock: Clock | None = None,
    background: BackgroundLoad | None = None,
    to_thread: Callable[[BackgroundLoad], Awaitable[Any]] = asyncio.to_thread,
) -> HarnessResult:
    """Run ``config.probes`` probes at ``config.rate_per_second`` while ``background`` runs.

    Background load failure never fails the run (it is recorded by the caller from the returned
    value of ``background``); a probe is never failed for being slow.
    """
    if config.rate_per_second <= 0 or config.probes < 0:
        raise ValueError("rate_per_second must be positive and probes non-negative")
    clk = clock or RealClock()
    started_at = datetime.now(UTC)
    load_task: asyncio.Future[Any] | None = None
    if background is not None:
        load_task = asyncio.ensure_future(to_thread(background))
    try:
        samples = await _launch(config, target, poster, catalog, feed, clk)
    finally:
        if load_task is not None:
            await asyncio.gather(load_task, return_exceptions=True)
    return HarnessResult(
        samples=samples,
        started_at=started_at,
        finished_at=datetime.now(UTC),
        background_ran=background is not None,
    )
