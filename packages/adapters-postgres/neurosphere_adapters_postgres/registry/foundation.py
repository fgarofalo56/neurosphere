"""Foundation ports on PostgreSQL: catalog, review queue, policy, revocation, audit, admin config.

Registered for ``aws``, ``gcp`` and ``kubernetes``; Azure keeps its own stores. The options each
factory accepts are the ones the API builders and the worker role builders pass to the same port
on Azure. ``graph_query`` and every port of another store stay unregistered, so they report
``platform_backend_missing``.

Worker ports are registered under their string values, because this package must not import
``services/workers``. ``worker_documents`` is not one of them: ``registry.dataplane`` says why, and
what PRP-90 registers. The API's ``api_audit_search_store`` is supplied by the API itself over the
``audit_store`` registered here.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from contextlib import AbstractAsyncContextManager
from enum import StrEnum
from typing import TYPE_CHECKING, Any, Final, cast

from neurosphere_core.errors import NeuroSphereError
from neurosphere_core.platform._names import DeploymentTarget
from neurosphere_core.platform.auth_hooks import ANALYTICS_POOL
from neurosphere_core.platform.errors import PortUnavailableError
from neurosphere_core.platform.registry import BackendContext, Backends, PortName
from neurosphere_core.platform.secret_refs import accepted_credential_kinds
from neurosphere_core.platform.startup import PLATFORM_STARTUP

from neurosphere_adapters_postgres.registry.composition import (
    PgDocuments,
    database_of,
    options_of,
    require_container,
    shared_database,
)

if TYPE_CHECKING:
    from neurosphere_core.platform.registry import BackendRegistry

    from neurosphere_adapters_postgres.foundation.admin_config import PostgresAdminConfigRepository
    from neurosphere_adapters_postgres.foundation.audit import PostgresAuditStore
    from neurosphere_adapters_postgres.foundation.policy import PostgresPolicyRepository
    from neurosphere_adapters_postgres.foundation.revocation import PostgresRevocationStore
    from neurosphere_adapters_postgres.pool import PgDatabase

__all__ = ["STEP", "TARGETS", "PostgresStartup", "WorkerPort", "register"]

TARGETS: Final = (DeploymentTarget.AWS, DeploymentTarget.GCP, DeploymentTarget.KUBERNETES)
#: The startup step readiness shows.
STEP: Final = "postgres"


class WorkerPort(StrEnum):
    """``WorkerPortName`` values of ``neurosphere_workers.runtime.backends``; a test pins them."""

    catalog_store = "worker_catalog_store"
    audit_chain = "worker_audit_chain"
    admin_config = "worker_admin_config"
    policy_stack_stores = "worker_policy_stack_stores"


#: A factory that also gets the target's live view of the registry (for the token provider).
_Factory = Callable[[BackendContext, Backends], object]


# -- core ports ------------------------------------------------------------------------------------


def _catalog_backend(ctx: BackendContext, backends: Backends) -> object:
    from neurosphere_adapters_postgres.foundation.catalog import PostgresDocBackend

    options = options_of(ctx, ("container",), "catalog_backend")
    require_container(options, "container", "catalog")
    return PostgresDocBackend(database_of(ctx, backends))


def _catalog_repository(ctx: BackendContext, backends: Backends) -> object:
    from neurosphere_adapters_postgres.foundation.catalog import PostgresCatalogRepository

    options = options_of(ctx, ("container",), "catalog_repository")
    require_container(options, "container", "catalog")
    return PostgresCatalogRepository(database_of(ctx, backends))


def _review_queue(ctx: BackendContext, backends: Backends) -> object:
    from neurosphere_adapters_postgres.foundation.review_queue import (
        REVIEW_QUEUE_CONTAINER,
        PostgresReviewQueue,
    )

    options = options_of(ctx, ("container",), "review_queue")
    require_container(options, "container", REVIEW_QUEUE_CONTAINER)
    return PostgresReviewQueue(database_of(ctx, backends))


def _policy(
    ctx: BackendContext, backends: Backends, options: Mapping[str, Any], key: str
) -> PostgresPolicyRepository:
    from neurosphere_adapters_postgres.foundation.policy import (
        POLICY_CONTAINER,
        PostgresPolicyRepository,
    )

    require_container(options, key, POLICY_CONTAINER)
    return PostgresPolicyRepository(database_of(ctx, backends))


def _policy_store(ctx: BackendContext, backends: Backends) -> object:
    return _policy(ctx, backends, options_of(ctx, ("container",), "policy_store"), "container")


def _policy_admin_store(ctx: BackendContext, backends: Backends) -> object:
    from neurosphere_adapters_postgres.foundation.policy import (
        POLICY_CONTAINER,
        PostgresPolicyAdminRepository,
    )

    options = options_of(ctx, ("container",), "policy_admin_store")
    require_container(options, "container", POLICY_CONTAINER)
    return PostgresPolicyAdminRepository(database_of(ctx, backends))


def _revocation(
    ctx: BackendContext, backends: Backends, options: Mapping[str, Any], key: str
) -> PostgresRevocationStore:
    from neurosphere_adapters_postgres.foundation.revocation import (
        REVOCATION_CONTAINER,
        PostgresRevocationStore,
    )

    require_container(options, key, REVOCATION_CONTAINER)
    kept = {k: v for k, v in options.items() if k == "retention_seconds"}
    return PostgresRevocationStore(database_of(ctx, backends), **kept)


def _revocation_store(ctx: BackendContext, backends: Backends) -> object:
    options = options_of(ctx, ("container", "retention_seconds"), "revocation_store")
    return _revocation(ctx, backends, options, "container")


def _revocation_reader(ctx: BackendContext, backends: Backends) -> object:
    """The same store: ``RevocationReader`` is its read side, which no retention affects."""
    options = options_of(ctx, ("container",), "revocation_reader")
    return _revocation(ctx, backends, options, "container")


def _audit(ctx: BackendContext, backends: Backends) -> PostgresAuditStore:
    from neurosphere_adapters_postgres.foundation.audit import PostgresAuditStore

    return PostgresAuditStore(database_of(ctx, backends))


def _audit_store(ctx: BackendContext, backends: Backends) -> object:
    options = options_of(ctx, ("container", "tail_container"), "audit_store")
    require_container(options, "container", "audit")
    require_container(options, "tail_container", "audit_tail")
    return _audit(ctx, backends)


def _admin_config(
    ctx: BackendContext, backends: Backends, **options: Any
) -> PostgresAdminConfigRepository:
    from neurosphere_adapters_postgres.foundation.admin_config import PostgresAdminConfigRepository

    repository = PostgresAdminConfigRepository(database_of(ctx, backends), **options)
    # Only references a reader of this platform can resolve may be stored (PRP-94).
    repository.accepted_kinds = accepted_credential_kinds(ctx.settings.platform)
    return repository


def _admin_config_store(ctx: BackendContext, backends: Backends) -> object:
    options = options_of(ctx, ("container", "cloud", "clock"), "admin_config_store")
    require_container(options, "container", "admin_config")
    return _admin_config(ctx, backends, **{k: v for k, v in options.items() if k != "container"})


# -- worker ports ----------------------------------------------------------------------------------


def _worker_catalog_store(ctx: BackendContext, backends: Backends) -> object:
    """``db`` is what ``PgDocuments.get_database_client`` returned."""
    from neurosphere_adapters_postgres.foundation.catalog import PostgresCatalogRepository

    handle = options_of(ctx, ("db",), "worker_catalog_store")["db"]
    if not isinstance(handle, PgDocuments):
        raise TypeError("option 'db' was not built by the PostgreSQL backend")
    return PostgresCatalogRepository(handle.db)


def _worker_audit_chain(ctx: BackendContext, backends: Backends) -> object:
    options_of(ctx, (), "worker_audit_chain")
    return _audit(ctx, backends)


def _worker_admin_config(ctx: BackendContext, backends: Backends) -> object:
    """Ignored options: ``shared`` chooses between the shared Cosmos client and one of its own,
    and ``cosmos_account`` names the account of the latter. Here it is always the composition's
    one database."""
    options_of(ctx, ("shared", "cosmos_account"), "worker_admin_config")
    return _admin_config(ctx, backends)


def _worker_policy_stack_stores(ctx: BackendContext, backends: Backends) -> object:
    """``(policy repository, revocation store)`` of the worker identity."""
    options = options_of(
        ctx,
        ("policy_container", "revocation_container", "retention_seconds"),
        "worker_policy_stack_stores",
    )
    return (
        _policy(ctx, backends, options, "policy_container"),
        _revocation(ctx, backends, options, "revocation_container"),
    )


# -- analytics -------------------------------------------------------------------------------------


class _AnalyticsPool:
    """The composition's database in the shape ``PostgresStatementExecutor`` acquires from."""

    def __init__(self, db: PgDatabase) -> None:
        self._db = db

    def acquire(self) -> AbstractAsyncContextManager[Any]:
        return self._db.connection()


def _analytics_pool(ctx: BackendContext, backends: Backends) -> object:
    """``async () -> pool`` for the PostgreSQL analytics executor (PRP-94).

    The one database of the composition, so analytics signs in like every store and adds no pool.
    The executor opens a read-only transaction with its own statement timeout per statement.
    """
    options_of(ctx, (), "analytics_pool")
    pool = _AnalyticsPool(shared_database(ctx, backends))

    async def factory() -> _AnalyticsPool:
        return pool

    return factory


# -- startup ---------------------------------------------------------------------------------------


class PostgresStartup:
    """``PlatformStartup``: verify the schema, then start the TTL sweeper.

    It never applies a migration, in any environment (the operator runs
    ``python -m neurosphere_adapters_postgres.schema --apply``). ``prepare`` raises
    ``PortUnavailableError`` with ``postgres_config``, ``postgres_auth_missing``,
    ``postgres_schema_drift`` or, for every other database failure (no connection, a refused
    login, a missing privilege), ``postgres_unavailable``.
    """

    def __init__(self, ctx: BackendContext, backends: Backends) -> None:
        self._ctx = ctx
        self._backends = backends

    @property
    def step(self) -> str:
        return STEP

    async def prepare(self) -> None:
        from neurosphere_adapters_postgres.errors import REASON_UNAVAILABLE
        from neurosphere_adapters_postgres.schema import verify_schema
        from neurosphere_adapters_postgres.ttl import TtlSweeper

        db = shared_database(self._ctx, self._backends)
        try:
            await verify_schema(db)
        except PortUnavailableError:
            raise
        except NeuroSphereError as exc:
            # The text of a taxonomy error is value-free; its reason may not be a startup one.
            raise PortUnavailableError(REASON_UNAVAILABLE, exc.detail) from None
        sweeper = TtlSweeper(db)
        if self._ctx.lifetime is not None:
            self._ctx.lifetime.register(sweeper)  # after the database, so it stops first
        sweeper.start()


def _platform_startup(ctx: BackendContext, backends: Backends) -> object:
    options_of(ctx, (), "platform_startup")
    return PostgresStartup(ctx, backends)


# -- registration ----------------------------------------------------------------------------------

_FACTORIES: Final[Mapping[PortName, _Factory]] = {
    PortName.catalog_backend: _catalog_backend,
    PortName.catalog_repository: _catalog_repository,
    PortName.review_queue: _review_queue,
    PortName.policy_store: _policy_store,
    PortName.policy_admin_store: _policy_admin_store,
    PortName.revocation_store: _revocation_store,
    PortName.revocation_reader: _revocation_reader,
    PortName.audit_store: _audit_store,
    PortName.admin_config_store: _admin_config_store,
    # The registry keys on the string value, so a worker name shares the table.
    cast(PortName, WorkerPort.catalog_store): _worker_catalog_store,
    cast(PortName, WorkerPort.audit_chain): _worker_audit_chain,
    cast(PortName, WorkerPort.admin_config): _worker_admin_config,
    cast(PortName, WorkerPort.policy_stack_stores): _worker_policy_stack_stores,
    PLATFORM_STARTUP: _platform_startup,
    ANALYTICS_POOL: _analytics_pool,
}


def _bind(factory: _Factory, backends: Backends) -> Callable[[BackendContext], object]:
    def build(ctx: BackendContext) -> object:
        return factory(ctx, backends)

    return build


def register(registry: BackendRegistry) -> None:
    """Register every foundation port for every target in :data:`TARGETS`."""
    for target in TARGETS:
        backends = registry.for_target(target)  # a live view: later registrations are visible
        for port, factory in _FACTORIES.items():
            registry.register(target, port, _bind(factory, backends))
