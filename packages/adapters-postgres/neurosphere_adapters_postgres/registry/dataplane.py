"""Data-plane ports on PostgreSQL (PRP-90): ledger, aggregates, outbox, checkpoints, ingestion
state, price snapshots, interaction index and capture policies, notification outbox, estate stores
and the lifecycle delete backends. Registered for ``aws``, ``gcp`` and ``kubernetes``.

``worker_documents`` returns ``PgDocuments``, the handle every other worker port takes. The workers
read it as "this platform has a document store"; a role that needs more than that asks for its own
port (``neurosphere_workers.runtime.factories``).

Core ports, the API's ``api_*`` names and the worker ``worker_*`` names are registered by their
string values, because this package imports neither service. The stores of the worker-owned
Protocols live in ``neurosphere_workers.postgres_stores``, loaded by name when a worker asks.
Nothing here imports ``asyncpg`` until a port is built.
"""

from __future__ import annotations

import asyncio
import importlib
import logging
import os
from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Any, Final, cast

from neurosphere_core.platform._names import DeploymentTarget
from neurosphere_core.platform.registry import BackendContext, Backends, PortName

from neurosphere_adapters_postgres.registry.composition import (
    PgDocuments,
    database_of,
    options_of,
    require_container,
    shared_database,
)

if TYPE_CHECKING:
    from neurosphere_core.platform.registry import BackendRegistry

__all__ = ["API_PORTS", "CORE_PORTS", "TARGETS", "WORKER_PORTS", "register"]

TARGETS: Final = (DeploymentTarget.AWS, DeploymentTarget.GCP, DeploymentTarget.KUBERNETES)
#: Loaded by name, never imported: this package must not depend on the workers.
_WORKER_STORES: Final = "neurosphere_workers.postgres_stores.ports"
_INTERACTION_CONTAINER_ENV: Final = "NS_INTERACTION_CONTENT_CONTAINER"
_log = logging.getLogger("neurosphere.workers.runtime")

_Factory = Callable[[BackendContext, Backends], object]


def _container(ctx: BackendContext, what: str, own: str, *extra: str) -> Mapping[str, Any]:
    options = options_of(ctx, ("container", *extra), what)
    require_container(options, "container", own)
    return options


# -- core ports ------------------------------------------------------------------------------------


def _ledger_store(ctx: BackendContext, backends: Backends) -> object:
    from neurosphere_adapters_postgres.dataplane.ledger import PgLedgerStore

    _container(ctx, "ledger_store", "cost-ledger")
    return PgLedgerStore(database_of(ctx, backends))


def _ledger_reader(ctx: BackendContext, backends: Backends) -> object:
    from neurosphere_core.ledger.service import StoreLedgerReader

    from neurosphere_adapters_postgres.dataplane.ledger import PgLedgerStore

    _container(ctx, "ledger_reader", "cost-ledger")
    return StoreLedgerReader(PgLedgerStore(database_of(ctx, backends)))


def _aggregate_store(ctx: BackendContext, backends: Backends) -> object:
    from neurosphere_adapters_postgres.dataplane.aggregates import PgAggregateStore

    _container(ctx, "aggregate_store", "aggregates")
    return PgAggregateStore(database_of(ctx, backends))


def _price_snapshot_store(ctx: BackendContext, backends: Backends) -> object:
    from neurosphere_adapters_postgres.dataplane.prices import PgPriceSnapshotStore

    options_of(ctx, ("client",), "price_snapshot_store")  # a Cosmos client; nothing to do here
    db = database_of(ctx, backends)
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None  # the store then uses the loop the pool is bound to
    return PgPriceSnapshotStore(db, loop=loop)


# -- API ports -------------------------------------------------------------------------------------


def _interaction_index(ctx: BackendContext, backends: Backends) -> object:
    from neurosphere_adapters_postgres.dataplane.interactions import PgInteractionIndex

    _container(ctx, "interaction_index", "interaction_index")
    return PgInteractionIndex(database_of(ctx, backends))


def _capture_policy_store(ctx: BackendContext, backends: Backends) -> object:
    from neurosphere_adapters_postgres.dataplane.capture_policies import PgCapturePolicyStore

    _container(ctx, "capture_policy_store", "interaction_capture_policies")
    return PgCapturePolicyStore(database_of(ctx, backends))


def _notification_outbox(ctx: BackendContext, backends: Backends) -> object:
    from neurosphere_adapters_postgres.dataplane.notifications import PgNotificationOutboxStore

    options = _container(ctx, "outbox_store", "notification_outbox", "row_ttl_seconds")
    kept = {k: v for k, v in options.items() if k == "row_ttl_seconds"}
    return PgNotificationOutboxStore(database_of(ctx, backends), **kept)


def _estate_status_store(ctx: BackendContext, backends: Backends) -> object:
    from neurosphere_adapters_postgres.dataplane.estate import PgConnectorStatusRepository

    _container(ctx, "estate_status_store", "connector_status")
    return PgConnectorStatusRepository(database_of(ctx, backends))


# -- worker ports ----------------------------------------------------------------------------------


def _handle(ctx: BackendContext, backends: Backends, what: str) -> PgDocuments:
    # ``cosmos_account`` and ``client_factory`` choose a Cosmos client: nothing to do here.
    options_of(ctx, ("cosmos_account", "client_factory"), what)
    return PgDocuments(shared_database(ctx, backends))


def _documents(ctx: BackendContext, backends: Backends) -> object:
    async def build() -> PgDocuments:
        return _handle(ctx, backends, "worker_documents")

    return build()


def _own_documents(ctx: BackendContext, backends: Backends) -> object:
    return _handle(ctx, backends, "worker_own_documents")


def _db_option(ctx: BackendContext, what: str) -> Any:
    handle = options_of(ctx, ("db",), what)["db"]
    if not isinstance(handle, PgDocuments):
        raise TypeError("option 'db' was not built by the PostgreSQL backend")
    return handle.db


def _aggregate_stores(ctx: BackendContext, backends: Backends) -> object:
    from neurosphere_adapters_postgres.dataplane.aggregates import PgAggregateStore
    from neurosphere_adapters_postgres.dataplane.ledger import PgLedgerStore

    db = _db_option(ctx, "worker_aggregate_stores")
    return PgAggregateStore(db), PgLedgerStore(db)


def _estate_stores(ctx: BackendContext, backends: Backends) -> object:
    from neurosphere_adapters_postgres.dataplane.estate import (
        PgConnectorStatusRepository,
        PgUsageReportRepository,
    )

    db = _db_option(ctx, "worker_estate_stores")
    statuses = PgConnectorStatusRepository(db)
    return statuses.leases, statuses, PgUsageReportRepository(db, statuses.leases)


def _lifecycle_documents(ctx: BackendContext, backends: Backends) -> object:
    """``(catalog backend, ledger backend)`` of one customer's lifecycle targets."""
    from neurosphere_adapters_postgres.dataplane.lifecycle_delete import (
        PgCatalogLifecycleBackend,
        PgLedgerLifecycleBackend,
    )

    options = options_of(ctx, ("db", "cloud", "customer_id"), "worker_lifecycle_documents")
    handle = options["db"]
    if not isinstance(handle, PgDocuments):
        raise TypeError("option 'db' was not built by the PostgreSQL backend")
    return (
        PgCatalogLifecycleBackend(
            handle.db, cloud=options["cloud"], customer_id=options["customer_id"]
        ),
        PgLedgerLifecycleBackend(handle.db, customer_id=options["customer_id"]),
    )


def _interaction_backends(ctx: BackendContext, backends: Backends) -> object:
    """``(None, None)``: there is no content store for interaction bodies off Azure yet (#723),
    and a purge must remove index and blob together. A request for the target then fails closed
    as ``unknown_target``."""
    options_of(ctx, (), "worker_interaction_backends")
    if os.environ.get(_INTERACTION_CONTAINER_ENV, "").strip():
        _log.warning(
            "lifecycle interaction target not registered",
            extra={
                "event": "worker.lifecycle_interaction_off",
                "reason": "interaction_content_store_unavailable",
            },
        )
    return None, None


def _worker_store(name: str) -> _Factory:
    def build(ctx: BackendContext, backends: Backends) -> object:
        factory: _Factory = getattr(importlib.import_module(_WORKER_STORES), name)
        return factory(ctx, backends)

    return build


# -- registration ----------------------------------------------------------------------------------

CORE_PORTS: Final[Mapping[PortName, _Factory]] = {
    PortName.ledger_store: _ledger_store,
    PortName.ledger_reader: _ledger_reader,
    PortName.aggregate_store: _aggregate_store,
    PortName.price_snapshot_store: _price_snapshot_store,
}
#: ``ApiPortName`` values of ``neurosphere_api.runtime.backends``; a test pins them.
API_PORTS: Final[Mapping[str, _Factory]] = {
    "api_interaction_index": _interaction_index,
    "api_capture_policy_store": _capture_policy_store,
    "api_outbox_store": _notification_outbox,
    "api_estate_status_store": _estate_status_store,
}
#: ``WorkerPortName`` values of ``neurosphere_workers.runtime.backends``; a test pins them.
WORKER_PORTS: Final[Mapping[str, _Factory]] = {
    "worker_documents": _documents,
    "worker_own_documents": _own_documents,
    "worker_runtime_checkpoints": _worker_store("runtime_checkpoints"),
    "worker_ingestion_stores": _worker_store("ingestion_stores"),
    "worker_price_snapshot_loader": _worker_store("price_snapshot_loader"),
    "worker_outbox_reader": _worker_store("outbox_reader"),
    "worker_projection_stores": _worker_store("projection_stores"),
    "worker_aggregate_stores": _aggregate_stores,
    "worker_estate_stores": _estate_stores,
    "worker_interaction_backends": _interaction_backends,
    "worker_interaction_index": _interaction_index,
    "worker_notification_outbox": _notification_outbox,
    "worker_lifecycle_documents": _lifecycle_documents,
}


def _bind(factory: _Factory, backends: Backends) -> Callable[[BackendContext], object]:
    def build(ctx: BackendContext) -> object:
        return factory(ctx, backends)

    return build


def register(registry: BackendRegistry) -> None:
    """Register every data-plane port for every target in :data:`TARGETS`."""
    named: dict[str, _Factory] = {**API_PORTS, **WORKER_PORTS}
    for target in TARGETS:
        backends = registry.for_target(target)  # a live view: later registrations are visible
        for port, factory in CORE_PORTS.items():
            registry.register(target, port, _bind(factory, backends))
        for name, factory in named.items():
            # The registry keys on the string value, so a service's name shares the table.
            registry.register(target, cast(PortName, name), _bind(factory, backends))
