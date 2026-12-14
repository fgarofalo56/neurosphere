"""``ConnectorRunner``: the generic scheduler of installed estate connectors (PRP-117).

One ``tick()`` looks at the enabled stored ``ConnectorConfig`` documents of estate kinds and starts
a run for every config that is due. Runs are independent tasks (bounded by ``max_concurrency``):
one slow or failing config never delays another. Each run takes the per-config lease, renews it
while the connector runs, applies a per-run timeout and writes ONE status document under the
lease fence. A runner that loses its lease stops and writes nothing over the new holder.

Configuration is read once (a restart applies changes, PRP-42 decision A1). The four shipped
kinds and ``otel`` have their own roles and are never scheduled here. Write-mode descriptors are
never scheduled but get a status document. Nothing is logged but connector kind, config id and a
reason code.
"""

from __future__ import annotations

import asyncio
import logging
import random
from collections.abc import Awaitable, Callable, Sequence
from datetime import datetime, timedelta
from typing import Final

from neurosphere_connector import ConnectorDescriptor
from neurosphere_connector.health import utc_now
from neurosphere_contracts.admin.v1.connector_config import ConnectorConfig
from neurosphere_core.admin.estate import (
    ConnectorLeaseStore,
    ConnectorStatus,
    ConnectorStatusRepository,
    LeaseLostError,
)

from neurosphere_workers.connector_runner.context import BuiltRun, RunContextFactory, RunnerPorts
from neurosphere_workers.connector_runner.discovery import BindingDiscovery, DescriptorDiscovery
from neurosphere_workers.connector_runner.lease import LeaseHandle, Sleep, run_with_lease
from neurosphere_workers.connector_runner.reasons import (
    CLOUD_UNSUPPORTED,
    CONNECTOR_NOT_INSTALLED,
    LEASE_LOST,
    NOT_BUILT,
    WRITE_NOT_SCHEDULED,
    is_hard_failure,
    reason_of,
)
from neurosphere_workers.connector_runner.schedule import Schedule, interval_seconds
from neurosphere_workers.connector_runner.settings import RunnerSettings
from neurosphere_workers.connector_runner.status import (
    RunOutcome,
    StatusWriter,
    classify_failure,
    classify_result,
)

__all__ = ["NON_ESTATE_KINDS", "ConfigSource", "ConnectorRunner"]

#: Kinds with their own worker roles (and ``otel``): never scheduled by this runner.
NON_ESTATE_KINDS: Final = frozenset(
    {"gateway_poll", "foundry_discovery", "billing_export", "azure_monitor_ai", "otel"}
)
STATIC_RECHECK_SECONDS: Final = 300
STORE_UNAVAILABLE: Final = "connector_config_store_unavailable"
_log = logging.getLogger("neurosphere.workers.connector_runner")

ConfigSource = Callable[[], Awaitable[Sequence[ConnectorConfig]]]


class ConnectorRunner:
    """Wire items 3 and 4 construct: ports, stores, discovery results and a config source."""

    def __init__(
        self,
        *,
        ports: RunnerPorts,
        leases: ConnectorLeaseStore,
        statuses: ConnectorStatusRepository,
        descriptors: DescriptorDiscovery,
        bindings: BindingDiscovery,
        configs: ConfigSource,
        settings: RunnerSettings | None = None,
        worker_id: str = "connector-runner",
        clock: Callable[[], datetime] = utc_now,
        sleep: Sleep = asyncio.sleep,
        rng: Callable[[], float] = random.random,
    ) -> None:
        self._settings = settings or RunnerSettings()
        self._ports = ports
        self._leases = leases
        self._descriptors = descriptors
        self._source = configs
        self._worker_id = worker_id
        self._clock = clock
        self._sleep = sleep
        self._factory = RunContextFactory(ports, bindings, clock=clock)
        self._writer = StatusWriter(
            statuses, customer_id=ports.customer_id, cloud=ports.cloud, clock=clock
        )
        self._statuses = statuses
        self._schedule = Schedule(self._settings, clock=clock, rng=rng)
        self._sem = asyncio.Semaphore(self._settings.max_concurrency)
        self._configs: list[ConnectorConfig] | None = None
        self._inflight: dict[str, asyncio.Task[None]] = {}
        self._idle_logged = False

    # -- public ---------------------------------------------------------------------------

    async def tick(self) -> None:
        """Start a run for every due config. Returns without waiting for the runs."""
        configs = await self._load()
        if not configs:
            if not self._idle_logged:
                self._idle_logged = True
                _log.info(
                    "connector runner idle: no enabled estate connector config",
                    extra={"event": "worker.connector_runner_idle"},
                )
            return
        for config in configs:
            config_id = config.connector_id.root
            if config_id in self._inflight or not self._schedule.is_due(config_id):
                continue
            await self._dispatch(config)

    async def drain(self) -> None:
        """Wait for every run in flight (tests and shutdown)."""
        tasks = list(self._inflight.values())
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    async def aclose(self) -> None:
        for task in list(self._inflight.values()):
            task.cancel()
        await self.drain()

    @property
    def in_flight(self) -> int:
        return len(self._inflight)

    # -- configs --------------------------------------------------------------------------

    async def _load(self) -> list[ConnectorConfig]:
        if self._configs is not None:
            return self._configs
        try:
            found = await self._source()
        except Exception:
            _log.warning(
                "connector config store unavailable",
                extra={"event": "worker.connector_runner_store", "reason": STORE_UNAVAILABLE},
            )
            return []
        prefix = f"{self._ports.cloud}:{self._ports.customer_id}:"
        self._configs = sorted(
            (
                c
                for c in found
                if c.enabled
                and c.connector_kind not in NON_ESTATE_KINDS
                and all(d.root.startswith(prefix) for d in c.domain_ids)
            ),
            key=lambda c: c.connector_id.root,
        )
        return self._configs

    # -- dispatch -------------------------------------------------------------------------

    async def _dispatch(self, config: ConnectorConfig) -> None:
        config_id, kind = config.connector_id.root, config.connector_kind
        descriptor = self._descriptors.found.get(kind)
        try:
            if descriptor is None:
                await self._writer.static(
                    config, None, state="not_built", reason=CONNECTOR_NOT_INSTALLED
                )
            elif self._ports.cloud not in descriptor.supported_clouds:
                await self._writer.static(
                    config, descriptor, state="idle", reason=CLOUD_UNSUPPORTED
                )
            elif descriptor.status == "not_built":
                await self._writer.static(config, descriptor, state="not_built", reason=NOT_BUILT)
            elif descriptor.mode == "write":
                await self._writer.static(
                    config, descriptor, state="idle", reason=WRITE_NOT_SCHEDULED
                )
            else:
                self._start(config, descriptor)
                return
        except Exception as exc:
            _log.warning(
                "connector status not written",
                extra={
                    "event": "worker.connector_runner_status_failed",
                    "connector_kind": kind,
                    "config_id": config_id,
                    "reason": reason_of(exc),
                },
            )
        self._schedule.succeeded(config_id, STATIC_RECHECK_SECONDS)

    def _start(self, config: ConnectorConfig, descriptor: ConnectorDescriptor) -> None:
        config_id = config.connector_id.root
        task = asyncio.ensure_future(self._guarded(config, descriptor))
        self._inflight[config_id] = task
        task.add_done_callback(lambda _t: self._inflight.pop(config_id, None))

    async def _guarded(self, config: ConnectorConfig, descriptor: ConnectorDescriptor) -> None:
        config_id = config.connector_id.root
        interval = interval_seconds(config, descriptor)
        try:
            async with self._sem:
                await self._run(config, descriptor, interval)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # a store outage must not leave an unobserved task exception
            self._schedule.failed(config_id, interval)
            _log.warning(
                "connector run failed",
                extra={
                    "event": "worker.connector_runner_run_failed",
                    "connector_kind": config.connector_kind,
                    "config_id": config_id,
                    "reason": reason_of(exc),
                },
            )

    # -- one run --------------------------------------------------------------------------

    async def _run(
        self, config: ConnectorConfig, descriptor: ConnectorDescriptor, interval: int
    ) -> None:
        config_id, kind = config.connector_id.root, config.connector_kind
        ttl = timedelta(seconds=self._settings.lease_seconds)
        lease = await self._leases.acquire(
            self._ports.customer_id, config_id, self._worker_id, now=self._clock(), ttl=ttl
        )
        if lease is None:
            self._schedule.deferred(config_id, interval)
            return
        handle = LeaseHandle(self._leases, lease, clock=self._clock, ttl=ttl)
        try:
            previous = await self._writer.previous(config_id)
            failures = max(
                self._schedule.failures(config_id), previous.consecutive_failures if previous else 0
            )
            outcome = await self._execute(config, descriptor, handle, previous, failures)
            await self._writer.record(
                handle, config, descriptor, outcome, previous, failures=failures + 1
            )
        except LeaseLostError:
            _log.warning(
                "connector lease lost; run stopped",
                extra={
                    "event": "worker.connector_runner_lease_lost",
                    "connector_kind": kind,
                    "config_id": config_id,
                    "reason": LEASE_LOST,
                },
            )
            self._schedule.deferred(config_id, interval)
            return
        finally:
            await handle.release()
        if outcome.success:
            self._schedule.succeeded(config_id, interval)
        else:
            self._schedule.failed(config_id, interval)
        _log.info(
            "connector run finished",
            extra={
                "event": "worker.connector_runner_run",
                "connector_kind": kind,
                "config_id": config_id,
                "state": outcome.state,
                "reason": outcome.reason,
            },
        )

    async def _execute(
        self,
        config: ConnectorConfig,
        descriptor: ConnectorDescriptor,
        handle: LeaseHandle,
        previous: ConnectorStatus | None,
        failures: int,
    ) -> RunOutcome:
        built: BuiltRun | None = None
        try:
            since = previous.freshness_watermark if previous is not None else None
            built = await self._factory.build(config, descriptor, handle, since=since)
            if descriptor.build is None:
                raise LookupError("descriptor has no build callable")
            connector = descriptor.build(built.ctx)
            result = await run_with_lease(
                handle,
                asyncio.wait_for(connector.collect(built.ctx), self._settings.run_timeout_seconds),
                renew_every=self._settings.lease_seconds / 3,
                sleep=self._sleep,
            )
            if built.event_sink is not None:
                await built.event_sink.flush()
            return classify_result(result)
        except (LeaseLostError, asyncio.CancelledError):
            raise
        except Exception as exc:
            return classify_failure(reason_of(exc), failures + 1, hard=is_hard_failure(exc))
        finally:
            if built is not None:
                await built.http.aclose()
