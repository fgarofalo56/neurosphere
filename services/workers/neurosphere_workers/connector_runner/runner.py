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

from neurosphere_connector import ConnectorDescriptor, EstateConnector, RunResult
from neurosphere_connector.health import utc_now
from neurosphere_contracts.admin.v1.connector_config import ConnectorConfig
from neurosphere_core.admin.estate import (
    ConnectorLeaseStore,
    ConnectorState,
    ConnectorStatus,
    ConnectorStatusRepository,
    LeaseLostError,
)

from neurosphere_workers.connector_runner.context import BuiltRun, RunContextFactory, RunnerPorts
from neurosphere_workers.connector_runner.discovery import BindingDiscovery, DescriptorDiscovery
from neurosphere_workers.connector_runner.lease import LeaseHandle, Sleep, run_with_lease
from neurosphere_workers.connector_runner.reasons import (
    CLOUD_UNSUPPORTED,
    CONFIG_OUTSIDE_DEPLOYMENT,
    CONNECTOR_NOT_INSTALLED,
    EVENTS_REJECTED,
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
    with_reason,
)

__all__ = ["NON_ESTATE_KINDS", "ConfigSource", "ConnectorRunner"]

#: Kinds with their own worker roles (and ``otel``): never scheduled by this runner.
NON_ESTATE_KINDS: Final = frozenset(
    {"gateway_poll", "foundry_discovery", "billing_export", "azure_monitor_ai", "otel"}
)
STATIC_RECHECK_SECONDS: Final = 300
STORE_UNAVAILABLE: Final = "connector_config_store_unavailable"
#: At most one config store outage warning per this many seconds.
STORE_WARN_SECONDS: Final = 300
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
        self._store_warned_at: datetime | None = None

    # -- public ---------------------------------------------------------------------------

    async def tick(self) -> None:
        """Start a run for every due config. Returns without waiting for the runs."""
        configs = await self._load()
        if configs is None:  # the config store is down: not the same thing as "no configs"
            return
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

    async def _load(self) -> list[ConnectorConfig] | None:
        """The enabled estate configs of this deployment; ``None`` while the store is down."""
        if self._configs is not None:
            return self._configs
        try:
            found = await self._source()
        except Exception:
            now = self._clock()
            warned = self._store_warned_at
            if warned is None or now - warned >= timedelta(seconds=STORE_WARN_SECONDS):
                self._store_warned_at = now
                _log.warning(
                    "connector config store unavailable",
                    extra={"event": "worker.connector_runner_store", "reason": STORE_UNAVAILABLE},
                )
            return None
        self._store_warned_at = None
        prefix = f"{self._ports.cloud}:{self._ports.customer_id}:"
        kept: list[ConnectorConfig] = []
        for c in found:
            if not c.enabled or c.connector_kind in NON_ESTATE_KINDS:
                continue
            if all(d.root.startswith(prefix) for d in c.domain_ids):
                kept.append(c)
                continue
            _log.warning(
                "connector config is outside this deployment's cloud or customer; ignored",
                extra={
                    "event": "worker.connector_runner_config_ignored",
                    "connector_kind": c.connector_kind,
                    "config_id": c.connector_id.root,
                    "reason": CONFIG_OUTSIDE_DEPLOYMENT,
                },
            )
        self._configs = sorted(kept, key=lambda c: c.connector_id.root)
        return self._configs

    # -- dispatch -------------------------------------------------------------------------

    async def _dispatch(self, config: ConnectorConfig) -> None:
        config_id, kind = config.connector_id.root, config.connector_kind
        descriptor = self._descriptors.found.get(kind)
        try:
            if descriptor is None:
                await self._static(config, None, "not_built", CONNECTOR_NOT_INSTALLED)
            elif self._ports.cloud not in descriptor.supported_clouds:
                await self._static(config, descriptor, "idle", CLOUD_UNSUPPORTED)
            elif descriptor.status == "not_built":
                await self._static(config, descriptor, "not_built", NOT_BUILT)
            elif descriptor.mode == "write":
                await self._static(config, descriptor, "idle", WRITE_NOT_SCHEDULED)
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

    async def _static(
        self,
        config: ConnectorConfig,
        descriptor: ConnectorDescriptor | None,
        state: ConnectorState,
        reason: str,
    ) -> None:
        """Write a no-run status under the config's lease, so a run in flight is not replaced."""
        ttl = timedelta(seconds=self._settings.lease_seconds)
        lease = await self._leases.acquire(
            self._ports.customer_id,
            config.connector_id.root,
            self._worker_id,
            now=self._clock(),
            ttl=ttl,
        )
        if lease is None:
            return
        handle = LeaseHandle(self._leases, lease, clock=self._clock, ttl=ttl)
        try:
            await self._writer.static(config, descriptor, state=state, reason=reason)
        finally:
            await handle.release()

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
            self._schedule.failed(
                config_id, interval, reason_of(exc), retryable=not is_hard_failure(exc)
            )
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
            # Another replica holds it: look again within the lease lifetime, so a holder that
            # died is replaced soon. The stored status decides whether a run is due.
            self._schedule.deferred(config_id, min(interval, self._settings.lease_seconds))
            return
        handle = LeaseHandle(self._leases, lease, clock=self._clock, ttl=ttl)
        try:
            previous = await self._writer.previous(config_id)
            due = self._due_at(previous, interval)
            if due is not None and self._clock() < due:
                # Another replica (or an earlier life of this one) already ran this config:
                # write nothing, give the lease back and wait the real remaining time.
                self._schedule.not_due_until(config_id, due)
                return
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
            self._schedule.deferred(config_id, min(interval, self._settings.lease_seconds))
            return
        finally:
            await handle.release()
        if outcome.success:
            self._schedule.succeeded(config_id, interval)
        else:
            self._schedule.failed(
                config_id,
                interval,
                outcome.reason,
                failures=failures + 1,
                retryable=outcome.retryable,
            )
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

    def _due_at(self, previous: ConnectorStatus | None, interval: int) -> datetime | None:
        """When the stored status says the next run is due (no jitter): ``last_run_at`` plus the
        interval, or after a failed run the wait ``Schedule.failure_wait`` gives for it.

        The document does not say whether the failure was retryable. ``failing`` may mean it was
        not, so it gets the short retry only when this runner counted the same failures itself:
        its own schedule has then already waited the right time.
        """
        if previous is None or previous.last_run_at is None:
            return None
        failures = previous.consecutive_failures
        wait = float(interval)
        if failures > 0:
            own = self._schedule.failures(previous.config_id) == failures
            wait = self._schedule.failure_wait(
                failures, interval, previous.reason, retryable=own or previous.state != "failing"
            )
        # A replica whose clock runs ahead must not park a config for longer than one wait.
        return min(
            previous.last_run_at + timedelta(seconds=wait),
            self._clock() + timedelta(seconds=wait),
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
            since = previous.resume_watermark if previous is not None else None
            built = await self._factory.build(config, descriptor, handle, since=since)
            if descriptor.build is None:
                raise LookupError("descriptor has no build callable")
            connector = descriptor.build(built.ctx)
            sink = built.event_sink
            result = await run_with_lease(
                handle,
                self._collect(connector, built),
                renew_every=self._settings.lease_seconds / 3,
                sleep=self._sleep,
            )
            outcome = classify_result(result)
            if sink is not None:
                if sink.rejected:
                    # The ingest API refused these events for good (validation), so the watermark
                    # still advances: re-sending them forever would not help. Counts only.
                    _log.warning(
                        "ingest rejected connector events",
                        extra={
                            "event": "worker.connector_events",
                            "connector_kind": descriptor.kind,
                            "config_id": config.connector_id.root,
                            "reason": EVENTS_REJECTED,
                            "accepted": sink.posted,
                            "rejected": sink.rejected,
                        },
                    )
                    outcome = with_reason(outcome, EVENTS_REJECTED)
            return with_reason(outcome, built.binding_reason)
        except (LeaseLostError, asyncio.CancelledError):
            raise
        except Exception as exc:
            return classify_failure(reason_of(exc), failures + 1, hard=is_hard_failure(exc))
        finally:
            if built is not None:
                await self._drain_hooks(config, built, handle)
                await built.http.aclose()

    async def _collect(self, connector: EstateConnector, built: BuiltRun) -> RunResult:
        """The connector's run and its event flush, both while the lease is being renewed."""
        result = await asyncio.wait_for(
            connector.collect(built.ctx), self._settings.run_timeout_seconds
        )
        if built.event_sink is not None:
            # A failed flush raises and the run is a failure: the watermark does not advance.
            await built.event_sink.flush()
        return result

    async def _drain_hooks(
        self, config: ConnectorConfig, built: BuiltRun, handle: LeaseHandle
    ) -> None:
        """Run the async rotation hooks a resolver signal queued; nothing else schedules them.

        The lease is no longer renewed here, so the hooks get one renewal interval and are not
        run at all once the lease is lost: another runner owns the config then.
        """
        try:
            handle.ensure()
        except LeaseLostError:
            return
        try:
            await asyncio.wait_for(
                built.ctx.credentials.drain_rotation_hooks(), self._settings.lease_seconds / 3
            )
        except Exception as exc:  # a connector's hook never changes the run's outcome
            _log.warning(
                "connector rotation hook failed",
                extra={
                    "event": "worker.connector_rotation_hook_failed",
                    "connector_kind": config.connector_kind,
                    "config_id": config.connector_id.root,
                    "reason": reason_of(exc),
                },
            )
