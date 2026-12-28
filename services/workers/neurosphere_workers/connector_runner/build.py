"""The ``connector_runner`` role builder (PRP-117 item 3): ``BUILDERS["connector_runner"]``.

Built from the public runtime modules only (``runtime.backends``, ``runtime.identity``): the
``runtime.factories`` module imports this one lazily for its ``BUILDERS`` table, so importing its
private helpers here would be a cycle (CodeQL ``py/unsafe-cyclic-import``).

Order, as ``build_gateway_poll`` does it: refuse on a platform without the ``documents`` and
``estate_stores`` ports first, then read the settings. With no enabled estate config stored the
runner logs ONE info line on its first tick and does nothing else: no connector is built, no vendor
client exists, no failure is reported. Configuration is read once (a restart applies changes).

The worker id is the lease holder. The lease treats an equal holder as the same owner, so two
processes must never share one: it carries the host name, the process id and 48 random bits, and is
made once per builder call (two builders in one process differ too).
"""

from __future__ import annotations

import asyncio
import os
import re
import socket
import uuid
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any, Final

import httpx
from neurosphere_contracts.admin.v1.connector_config import ConnectorConfig
from neurosphere_core.admin import CosmosAdminConfigRepository
from neurosphere_core.audit import AuditRepository
from neurosphere_core.clients import ClientLifetime
from neurosphere_core.cloud import CloudName
from neurosphere_core.platform.errors import PortUnavailableError

from neurosphere_workers.agent_identity.wiring import LazyScopeProvider
from neurosphere_workers.connector_config.resolve import build_reader
from neurosphere_workers.connector_config.settings import ConnectorConfigSettings
from neurosphere_workers.connector_runner.context import RunnerPorts
from neurosphere_workers.connector_runner.discovery import discover_bindings, discover_descriptors
from neurosphere_workers.connector_runner.runner import ConnectorRunner
from neurosphere_workers.connector_runner.settings import RunnerSettings
from neurosphere_workers.connector_runner.sink_events import EventPoster, IngestPoster
from neurosphere_workers.runtime.adapters import PeriodicTick, TickWorker, WorkerRole
from neurosphere_workers.runtime.backends import (
    WorkerBackends,
    WorkerPortName,
    select_worker_backends,
)
from neurosphere_workers.runtime.identity import build_identity, build_policy_stack

if TYPE_CHECKING:
    from neurosphere_workers.runtime.factories import RuntimeConfig
    from neurosphere_workers.runtime.supervisor import RoleRunnable

__all__ = ["ROLE_NAME", "build_connector_runner", "new_worker_id"]

ROLE_NAME: Final = "connector_runner"
_CONNECTOR_CONFIG: Final = "connector_config"
_ID_CHARS: Final = re.compile(r"[^A-Za-z0-9._-]")
_HOST_MAX: Final = 60


def new_worker_id() -> str:
    """A lease holder id unique to this call: host, process id and 48 random bits."""
    host = _ID_CHARS.sub("-", socket.gethostname())[:_HOST_MAX] or "host"
    return f"cr-{host}-{os.getpid()}-{uuid.uuid4().hex[:12]}"


def _require_backend(backends: WorkerBackends, cfg: RuntimeConfig, port: WorkerPortName) -> None:
    """Refuse before any settings read when the platform has no backend for ``port``."""
    if not backends.supports(port):
        raise PortUnavailableError(
            "platform_backend_missing",
            f"no backend for {port.value} on {cfg.settings.platform.value}",
        )


class _SharedHttp:
    """One plain HTTP client for the ingest API, made on first use and closed with the role."""

    def __init__(self, lifetime: ClientLifetime) -> None:
        self._lifetime = lifetime
        self._client: httpx.AsyncClient | None = None

    def client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=httpx.Timeout(30.0))
            self._lifetime.register(_Closable(self._client))
        return self._client


class _Closable:
    def __init__(self, client: httpx.AsyncClient) -> None:
        self._client = client

    async def close(self) -> None:
        await self._client.aclose()


class _RunnerShutdown:
    """Registered with the client lifetime so ``aclose()`` cancels in-flight runs and releases
    their leases before the stores close (the lifetime closes in reverse order)."""

    def __init__(self, runner: ConnectorRunner) -> None:
        self._runner = runner

    async def close(self) -> None:
        await self._runner.aclose()


def _poster_factory(base_url: str | None, shared: _SharedHttp) -> Any:
    if base_url is None:
        return None

    def make(producer_id: str, secret: str) -> EventPoster:
        return IngestPoster(
            shared.client(), base_url=base_url, producer_id=producer_id, secret=secret
        )

    return make


def _config_source(
    repository: CosmosAdminConfigRepository, customer_id: str, timeout_seconds: float
) -> Any:
    async def configs() -> Sequence[ConnectorConfig]:
        documents = await asyncio.wait_for(
            repository.list_by_kind(customer_id, _CONNECTOR_CONFIG), timeout_seconds
        )
        return [d.body for d in documents if isinstance(d.body, ConnectorConfig)]

    return configs


async def build_connector_runner(cfg: RuntimeConfig, lifetime: ClientLifetime) -> RoleRunnable:
    backends = select_worker_backends(cfg.settings)
    _require_backend(backends, cfg, WorkerPortName.documents)
    _require_backend(backends, cfg, WorkerPortName.estate_stores)
    _require_backend(backends, cfg, WorkerPortName.azure_workload_identity)  # Key Vault
    settings = RunnerSettings()
    options = ConnectorConfigSettings()
    customer = cfg.customer_id
    database = cfg.store.database
    cosmos = await backends.aport(
        WorkerPortName.documents,
        cfg.settings,
        lifetime=lifetime,
        database=database,
        cosmos_account=cfg.store.cosmos_account,
    )
    db = cosmos.get_database_client(database)

    def scopes() -> Any:
        stack = build_policy_stack(
            cfg.settings, cosmos=cosmos, auth=cfg.auth, store=cfg.store, tenant_id=cfg.tenant_id
        )
        return build_identity(
            cfg.settings, stack=stack, worker=cfg.worker, customer_id=customer
        ).scope_provider

    catalog = backends.port(
        WorkerPortName.catalog_store, cfg.settings, documents=cosmos, database=database, db=db
    )
    audit = AuditRepository(
        backends.port(WorkerPortName.audit_chain, cfg.settings, documents=cosmos, database=database)
    )
    leases, statuses, usage = backends.port(
        WorkerPortName.estate_stores, cfg.settings, documents=cosmos, database=database, db=db
    )
    cloud = CloudName(cfg.cloud)
    shared = _SharedHttp(lifetime)
    ports = RunnerPorts(
        customer_id=customer,
        cloud=cfg.cloud,
        catalog=catalog,
        scopes=LazyScopeProvider(scopes),
        audit=audit,
        usage=usage,
        secret_reader=lambda _config: build_reader(
            cloud, client_id=None, timeout=options.timeout_seconds
        ),
        poster_factory=_poster_factory(settings.api_base_url, shared),
    )
    runner = ConnectorRunner(
        ports=ports,
        leases=leases,
        statuses=statuses,
        descriptors=discover_descriptors(),
        bindings=discover_bindings(),
        configs=_config_source(
            CosmosAdminConfigRepository.from_client(
                cosmos,
                database=database,
                cloud=cfg.cloud,  # type: ignore[arg-type]
            ),
            customer,
            options.timeout_seconds,
        ),
        settings=settings,
        worker_id=new_worker_id(),
    )
    # Registered last, so it closes first: in-flight runs are cancelled and leases released while
    # the stores are still open.
    lifetime.register(_RunnerShutdown(runner))
    tick = PeriodicTick(runner.tick, settings.tick_seconds)
    return WorkerRole(TickWorker(ROLE_NAME, tick), idle_seconds=cfg.worker.poll_seconds)
