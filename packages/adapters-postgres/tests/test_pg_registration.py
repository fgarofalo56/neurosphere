"""PRP-89 item 6: what the PostgreSQL adapter registers, without a server."""

from __future__ import annotations

import gc
import weakref
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, cast

import neurosphere_adapters_postgres.schema as schema_module
import neurosphere_adapters_postgres.ttl as ttl_module
import pytest
from neurosphere_adapters_postgres import errors
from neurosphere_adapters_postgres.errors import SchemaDriftError
from neurosphere_adapters_postgres.foundation.admin_config import PostgresAdminConfigRepository
from neurosphere_adapters_postgres.foundation.audit import PostgresAuditStore
from neurosphere_adapters_postgres.foundation.catalog import (
    PostgresCatalogRepository,
    PostgresDocBackend,
)
from neurosphere_adapters_postgres.foundation.policy import (
    PostgresPolicyAdminRepository,
    PostgresPolicyRepository,
)
from neurosphere_adapters_postgres.foundation.review_queue import PostgresReviewQueue
from neurosphere_adapters_postgres.foundation.revocation import PostgresRevocationStore
from neurosphere_adapters_postgres.pool import PgDatabase
from neurosphere_adapters_postgres.registration import register
from neurosphere_adapters_postgres.registry import dataplane
from neurosphere_adapters_postgres.registry.composition import PgDocuments, shared_database
from neurosphere_adapters_postgres.registry.foundation import WorkerPort
from neurosphere_core.clients.lifetime import ClientLifetime
from neurosphere_core.cloud import Settings
from neurosphere_core.errors import DependencyTransientError, ForbiddenError, InternalError
from neurosphere_core.platform import DeploymentTarget
from neurosphere_core.platform.errors import PortUnavailableError
from neurosphere_core.platform.ports.tokens import AccessToken
from neurosphere_core.platform.registry import BackendContext, BackendRegistry, Backends, PortName
from neurosphere_core.platform.startup import PLATFORM_STARTUP, PlatformStartup
from pydantic import SecretStr

TARGETS = (DeploymentTarget.AWS, DeploymentTarget.GCP, DeploymentTarget.KUBERNETES)
CORE: Mapping[PortName, type] = {
    PortName.catalog_backend: PostgresDocBackend,
    PortName.catalog_repository: PostgresCatalogRepository,
    PortName.review_queue: PostgresReviewQueue,
    PortName.policy_store: PostgresPolicyRepository,
    PortName.policy_admin_store: PostgresPolicyAdminRepository,
    PortName.revocation_store: PostgresRevocationStore,
    PortName.revocation_reader: PostgresRevocationStore,
    PortName.audit_store: PostgresAuditStore,
    PortName.admin_config_store: PostgresAdminConfigRepository,
}
#: The options the API builders and the worker role builders pass to each port today.
OPTIONS: Mapping[str, Mapping[str, Any]] = {
    "catalog_repository": {"container": "catalog"},
    "policy_store": {"container": "policy"},
    "policy_admin_store": {"container": "policy"},
    "revocation_store": {"container": "revocations", "retention_seconds": 60},
    "audit_store": {"container": "audit", "tail_container": "audit_tail"},
    "admin_config_store": {"container": "admin_config", "cloud": "commercial", "clock": None},
    "worker_admin_config": {"shared": True, "cosmos_account": "ignored"},
    "worker_policy_stack_stores": {
        "policy_container": "policy",
        "revocation_container": "revocations",
        "retention_seconds": 60,
    },
}
HOST, USER, WORD = "db-marker.internal", "marker_user", "Tr0ub4dor-marker"


@dataclass(frozen=True, kw_only=True)
class Context(BackendContext):
    """The shape of the API's and the workers' contexts, which this package must not import."""

    options: Mapping[str, Any] = field(default_factory=dict)
    documents: Any = None


@pytest.fixture(autouse=True)
def _environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("SCHEMA", "SSLMODE", "AUTH", "PASSWORD", "PORT", "POOL_MAX"):
        monkeypatch.delenv(f"NS_POSTGRES_{name}", raising=False)
    for name, value in {
        "HOST": HOST,
        "DATABASE": "neurosphere",
        "USER": USER,
        "AUTH": "password",
        "PASSWORD": WORD,
    }.items():
        monkeypatch.setenv(f"NS_POSTGRES_{name}", value)


def _backends(target: DeploymentTarget = DeploymentTarget.KUBERNETES) -> Backends:
    registry = BackendRegistry()
    register(registry)
    return registry.for_target(target)


def _context(lifetime: ClientLifetime | None, documents: Any = None, **options: Any) -> Context:
    settings = Settings(env="local", platform=DeploymentTarget.KUBERNETES)
    return Context(
        settings=settings,
        platform_profile=settings.platform_profile,
        environ={},
        lifetime=lifetime,
        options=options,
        documents=documents,
    )


def _db(store: Any) -> PgDatabase:
    """The database a store is bound to, wherever the store keeps it."""
    for name in ("_db", "_rows", "_docs", "_backend", "db"):
        value = getattr(store, name, None)
        if isinstance(value, PgDatabase):
            return value
        if value is not None:
            return _db(value)
    raise AssertionError(f"no database in {type(store).__name__}: {sorted(vars(store))}")


def _worker(port: WorkerPort) -> PortName:
    return cast(PortName, port)


# -- what is registered --------------------------------------------------------------------------


@pytest.mark.parametrize("target", TARGETS)
def test_the_foundation_ports_are_registered_and_no_others(target: DeploymentTarget) -> None:
    backends = _backends(target)
    assert {port for port in PortName if backends.supports(port)} == set(CORE) | set(
        dataplane.CORE_PORTS
    )
    assert all(backends.supports(_worker(port)) for port in WorkerPort)
    assert backends.supports(PLATFORM_STARTUP)


@pytest.mark.parametrize("target", TARGETS)
def test_exactly_these_worker_ports_are_registered(target: DeploymentTarget) -> None:
    """A role runs off Azure only when every port it asks for is here, so the list is pinned."""
    from neurosphere_workers.runtime.backends import WorkerPortName

    backends = _backends(target)
    served = {port.value for port in WorkerPortName if backends.supports(cast(PortName, port))}
    assert served == {port.value for port in WorkerPort} | set(dataplane.WORKER_PORTS)
    assert served.isdisjoint(
        {
            "worker_lifecycle_stores",
            "worker_policy_eval_backends",
            "worker_azure_workload_identity",
            "worker_hitl_stores",
            "worker_action_stores",
            "worker_gateway_store",
        }
    )


def test_the_service_port_names_are_those_of_the_services() -> None:
    from neurosphere_api.runtime.backends.ports import ApiPortName
    from neurosphere_workers.runtime.backends import WorkerPortName

    assert set(dataplane.API_PORTS) <= {port.value for port in ApiPortName}
    assert set(dataplane.WORKER_PORTS) <= {port.value for port in WorkerPortName}


def test_azure_gets_nothing() -> None:
    backends = _backends(DeploymentTarget.AZURE)
    names = (*PortName, *map(_worker, WorkerPort), PLATFORM_STARTUP)
    assert not any(backends.supports(port) for port in names)


def test_the_worker_names_are_those_of_the_workers() -> None:
    from neurosphere_workers.runtime.backends import WorkerPortName

    assert {port.name: port.value for port in WorkerPort}.items() <= {
        port.name: port.value for port in WorkerPortName
    }.items()


@pytest.mark.parametrize("port", sorted(CORE), ids=str)
async def test_a_core_port_builds_its_store_with_the_options_of_its_caller(port: PortName) -> None:
    async with ClientLifetime() as lifetime:
        store = _backends().create(port, _context(lifetime, **OPTIONS.get(port.value, {})))
        assert type(store) is CORE[port]
        assert type(_backends().create(port, _context(lifetime))) is CORE[port]


async def test_the_retention_option_reaches_the_revocation_store() -> None:
    async with ClientLifetime() as lifetime:
        with pytest.raises(ValueError, match="retention_seconds"):
            _backends().create(PortName.revocation_store, _context(lifetime, retention_seconds=0))


# -- strict options ------------------------------------------------------------------------------


@pytest.mark.parametrize("port", [*CORE, *map(_worker, WorkerPort), PLATFORM_STARTUP], ids=str)
async def test_an_unknown_option_is_refused_by_name(port: PortName) -> None:
    async with ClientLifetime() as lifetime:
        with pytest.raises(TypeError, match="contaner"):
            _backends().create(port, _context(lifetime, contaner="x"))


@pytest.mark.parametrize(
    ("port", "option"),
    [
        *((port.value, "container") for port in CORE),
        ("audit_store", "tail_container"),
        ("worker_policy_stack_stores", "policy_container"),
        ("worker_policy_stack_stores", "revocation_container"),
    ],
)
async def test_a_container_of_another_name_is_refused(port: str, option: str) -> None:
    async with ClientLifetime() as lifetime:
        options = {**OPTIONS.get(port, {}), option: "elsewhere-marker"}
        with pytest.raises(PortUnavailableError) as caught:
            _backends().create(cast(PortName, port), _context(lifetime, **options))
    assert caught.value.reason == "postgres_config"
    assert option in str(caught.value)
    assert "elsewhere-marker" not in str(caught.value)


# -- one database per composition ------------------------------------------------------------------


async def test_every_port_of_one_composition_shares_one_database() -> None:
    backends, other = _backends(), _backends()  # the workers select their backends per call
    async with ClientLifetime() as lifetime, ClientLifetime() as second:
        stores = [backends.create(port, _context(lifetime)) for port in CORE]
        stores.append(other.create(_worker(WorkerPort.admin_config), _context(lifetime)))
        assert len({id(_db(store)) for store in stores}) == 1
        elsewhere = backends.create(PortName.audit_store, _context(second))
        assert _db(elsewhere) is not _db(stores[0])


async def test_the_worker_ports_take_the_database_of_the_documents_handle() -> None:
    """With the handle PRP-90's ``worker_documents`` returns (see ``registry.dataplane``)."""
    backends = _backends()
    async with ClientLifetime() as lifetime:
        documents = PgDocuments(shared_database(_context(lifetime), backends))
        database = documents.get_database_client("neurosphere")
        # As ``runtime.factories._store``: no lifetime, only the handle.
        catalog = backends.create(
            _worker(WorkerPort.catalog_store), _context(None, documents, db=database)
        )
        audit = backends.create(_worker(WorkerPort.audit_chain), _context(None, documents))
        admin = backends.create(
            _worker(WorkerPort.admin_config),
            _context(None, documents, **OPTIONS["worker_admin_config"]),
        )
        policy, revocation = cast(
            Any,
            backends.create(
                _worker(WorkerPort.policy_stack_stores),
                _context(None, documents, **OPTIONS["worker_policy_stack_stores"]),
            ),
        )
        assert type(catalog) is PostgresCatalogRepository
        assert type(policy) is PostgresPolicyRepository
        assert type(revocation) is PostgresRevocationStore
        for store in (catalog, audit, admin, policy, revocation):
            assert _db(store) is documents.db
        with pytest.raises(PortUnavailableError) as caught:
            database.get_container_client("cost-ledger")
    assert caught.value.reason == "platform_backend_missing"


async def test_a_foreign_handle_or_no_owner_is_a_wiring_error() -> None:
    backends = _backends()
    for ctx in (_context(None), _context(None, object())):
        with pytest.raises(TypeError):
            backends.create(PortName.audit_store, ctx)
    with pytest.raises(TypeError):
        backends.create(_worker(WorkerPort.catalog_store), _context(None, db=object()))


async def test_a_composition_is_not_kept_alive(monkeypatch: pytest.MonkeyPatch) -> None:
    """Not even when the token provider refers to the context that holds the lifetime."""
    monkeypatch.setenv("NS_POSTGRES_AUTH", "token")
    monkeypatch.delenv("NS_POSTGRES_PASSWORD")
    registry = BackendRegistry()
    register(registry)
    registry.register(DeploymentTarget.KUBERNETES, PortName.token_provider, Tokens)
    lifetime = ClientLifetime()
    store = registry.for_target(DeploymentTarget.KUBERNETES).create(
        PortName.audit_store, _context(lifetime)
    )
    gone = weakref.ref(lifetime), weakref.ref(_db(store))
    del lifetime, store
    gc.collect()
    assert [reference() for reference in gone] == [None, None]


# -- settings and credentials ----------------------------------------------------------------------


class Tokens:
    def __init__(self, ctx: BackendContext) -> None:
        self.ctx = ctx
        self.closed = False

    async def get_token(self, *scopes: str) -> AccessToken:
        return AccessToken(token=SecretStr("t"), expires_on=0)

    async def close(self) -> None:
        self.closed = True


async def test_bad_settings_are_one_reason_code_and_no_value(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NS_POSTGRES_PORT", "70000")
    monkeypatch.setenv("NS_POSTGRES_HOST", f"postgres://{USER}:{WORD}@{HOST}")
    async with ClientLifetime() as lifetime:
        for port in (PortName.audit_store, PortName.policy_store):
            with pytest.raises(PortUnavailableError) as caught:
                _backends().create(port, _context(lifetime))
            assert caught.value.reason == errors.REASON_CONFIG
            text = f"{caught.value!s} {caught.value!r}"
            assert "/port" in text
            assert not [value for value in (HOST, USER, WORD, "70000") if value in text]
            assert caught.value.__cause__ is None


async def test_token_auth_without_a_provider_has_its_own_reason(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NS_POSTGRES_AUTH", "token")
    monkeypatch.delenv("NS_POSTGRES_PASSWORD")
    async with ClientLifetime() as lifetime:
        with pytest.raises(PortUnavailableError) as caught:
            _backends().create(PortName.audit_store, _context(lifetime))
    assert caught.value.reason == errors.REASON_AUTH_MISSING


async def test_the_token_provider_is_found_on_the_same_registry_and_target(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NS_POSTGRES_AUTH", "token")
    monkeypatch.delenv("NS_POSTGRES_PASSWORD")
    built: list[Tokens] = []

    def provider(ctx: BackendContext) -> object:
        built.append(Tokens(ctx))
        return built[-1]

    registry = BackendRegistry()
    register(registry)
    backends = registry.for_target(DeploymentTarget.KUBERNETES)
    registry.register(DeploymentTarget.AWS, PortName.token_provider, provider)
    async with ClientLifetime() as lifetime:
        ctx = _context(lifetime, container="audit")
        with pytest.raises(PortUnavailableError):  # another target's provider does not count
            backends.create(PortName.audit_store, ctx)
        # Registered AFTER this package, as PRP-94 may be.
        registry.register(DeploymentTarget.KUBERNETES, PortName.token_provider, provider)
        backends.create(PortName.audit_store, ctx)
        backends.create(PortName.policy_store, _context(lifetime))
        assert len(built) == 1
        assert cast(Context, built[0].ctx).options == {}  # not the store's options
        assert built[0].ctx.lifetime is lifetime
    assert built[0].closed


async def test_password_auth_never_asks_for_a_token_provider() -> None:
    def provider(ctx: BackendContext) -> object:
        raise AssertionError("AUTH=password needs no token provider")

    registry = BackendRegistry()
    register(registry)
    registry.register(DeploymentTarget.KUBERNETES, PortName.token_provider, provider)
    async with ClientLifetime() as lifetime:
        registry.for_target(DeploymentTarget.KUBERNETES).create(
            PortName.audit_store, _context(lifetime)
        )


# -- startup -----------------------------------------------------------------------------------


async def test_startup_verifies_then_sweeps_and_closes_the_sweeper_first(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events: list[Any] = []

    async def verify(db: PgDatabase) -> None:
        events.append(("verify", db))

    async def close_database(self: PgDatabase) -> None:
        events.append("close database")

    class Sweeper:
        def __init__(self, db: PgDatabase) -> None:
            events.append(("sweeper", db))

        def start(self) -> None:
            events.append("start")

        async def close(self) -> None:
            events.append("close sweeper")

    monkeypatch.setattr(schema_module, "verify_schema", verify)
    monkeypatch.setattr(ttl_module, "TtlSweeper", Sweeper)
    monkeypatch.setattr(PgDatabase, "close", close_database)
    backends = _backends()
    async with ClientLifetime() as lifetime:
        startup = backends.create(PLATFORM_STARTUP, _context(lifetime))
        assert isinstance(startup, PlatformStartup)
        assert startup.step == "postgres"
        assert events == []
        db = _db(backends.create(PortName.audit_store, _context(lifetime)))
        await startup.prepare()
        assert events == [("verify", db), ("sweeper", db), "start"]
    assert events[3:] == ["close sweeper", "close database"]


@pytest.mark.parametrize(
    ("failure", "reason"),
    [
        (SchemaDriftError("never applied"), "postgres_schema_drift"),
        (PortUnavailableError("postgres_config", "check the CA file"), "postgres_config"),
        (DependencyTransientError("x", reason="postgres_unavailable"), "postgres_unavailable"),
        (ForbiddenError("the database refused the credential"), "postgres_unavailable"),
        (InternalError("x", reason="postgres_error"), "postgres_unavailable"),
    ],
)
async def test_a_failed_check_is_a_reason_and_starts_no_sweeper(
    monkeypatch: pytest.MonkeyPatch, failure: Exception, reason: str
) -> None:
    async def verify(db: PgDatabase) -> None:
        raise failure

    def no_sweeper(db: PgDatabase) -> Any:
        raise AssertionError("the sweeper must not start on an unverified schema")

    monkeypatch.setattr(schema_module, "verify_schema", verify)
    monkeypatch.setattr(ttl_module, "TtlSweeper", no_sweeper)
    async with ClientLifetime() as lifetime:
        startup = cast(PlatformStartup, _backends().create(PLATFORM_STARTUP, _context(lifetime)))
        with pytest.raises(PortUnavailableError) as caught:
            await startup.prepare()
    assert caught.value.reason == reason


async def test_startup_reports_unusable_settings_from_prepare(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The factory never raises: the composition must still boot and say why it is not ready."""
    monkeypatch.delenv("NS_POSTGRES_HOST")
    async with ClientLifetime() as lifetime:
        startup = cast(PlatformStartup, _backends().create(PLATFORM_STARTUP, _context(lifetime)))
        with pytest.raises(PortUnavailableError) as caught:
            await startup.prepare()
    assert caught.value.reason == "postgres_config"
