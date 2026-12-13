"""What every port factory of this package shares: strict options and one database.

**One ``PgDatabase`` per composition.** The composition is identified by its ``ClientLifetime``.
The lifetime owns the database (it is registered there for close); the table below holds both ends
weakly, so neither a lifetime nor a pool outlives its composition, even when the token provider
refers back to the lifetime. The API hands the lifetime to every factory. The workers hand most
factories only the ``documents`` handle, so that handle (:class:`PgDocuments`) carries the database.

**Options are strict**, as in ``neurosphere_core.platform.azure.stores``: an unknown key raises
``TypeError``. A container name that is not the store's own table is refused
(``postgres_config``), because the tables come from the migrations and cannot be renamed.

This module is import-light: the modules that load ``asyncpg`` are imported inside the functions.
"""

from __future__ import annotations

import threading
from collections.abc import Collection, Mapping
from dataclasses import replace
from typing import TYPE_CHECKING, Any, Final
from weakref import WeakKeyDictionary, ref

from neurosphere_core.errors import InvalidSchemaError
from neurosphere_core.platform.errors import PortUnavailableError
from neurosphere_core.platform.registry import BackendContext, Backends, PortName

if TYPE_CHECKING:
    from neurosphere_core.clients.lifetime import ClientLifetime
    from neurosphere_core.platform.ports.tokens import TokenProvider

    from neurosphere_adapters_postgres.pool import PgDatabase
    from neurosphere_adapters_postgres.settings import PostgresSettings

__all__ = ["PgDocuments", "database_of", "options_of", "require_container", "shared_database"]

_guard = threading.Lock()
_databases: Final[WeakKeyDictionary[ClientLifetime, ref[PgDatabase]]] = WeakKeyDictionary()


class PgDocuments:
    """The workers' ``documents`` handle: the composition's database behind the client slice the
    role builders use.

    Builders call ``get_database_client(name)`` and pass the result on as the ``db`` option. The
    worker ports accept this handle; the port that returns it is PRP-90's (``registry.dataplane``).
    """

    def __init__(self, db: PgDatabase) -> None:
        self.db = db

    def get_database_client(self, database: str) -> PgDocuments:
        """The same handle. ``database`` is a Cosmos database name; the PostgreSQL database and
        schema come from ``NS_POSTGRES_*``."""
        return self

    def get_container_client(self, container: str) -> Any:
        """Refused: only a store that has no PostgreSQL backend still asks for a container."""
        raise PortUnavailableError(
            "platform_backend_missing", "there are no Cosmos containers on this platform"
        )


def options_of(ctx: BackendContext, allowed: Collection[str], what: str) -> Mapping[str, Any]:
    """The call's options; a key outside ``allowed`` raises ``TypeError``.

    The context classes of the API and the workers both carry ``options``, but this package must
    not import either service, so the attribute is read by name.
    """
    options: Mapping[str, Any] = getattr(ctx, "options", {})
    for key in sorted(options):
        if key not in allowed:
            raise TypeError(f"unknown option {key!r} for {what}; allowed: {sorted(allowed)}")
    return options


def require_container(options: Mapping[str, Any], key: str, own: str) -> None:
    """Refuse a container name other than the store's own table (an absent one means its own)."""
    if key in options and options[key] != own:
        raise PortUnavailableError(
            "postgres_config", f"option {key!r} must name the table {own!r} on PostgreSQL"
        )


def _settings(ctx: BackendContext) -> PostgresSettings:
    from neurosphere_adapters_postgres.settings import load_postgres_settings

    try:
        return load_postgres_settings(ctx.settings.env)
    except InvalidSchemaError as exc:
        # Setting names and rules only; the loader never repeats a value.
        issues = "; ".join(f"{issue.pointer}: {issue.detail}" for issue in exc.errors or ())
        raise PortUnavailableError(
            "postgres_config", f"the PostgreSQL settings are invalid ({issues})"
        ) from None


def _token_provider(ctx: BackendContext, backends: Backends) -> TokenProvider | None:
    """The target's own ``token_provider`` port, looked up when the database is built."""
    if not backends.supports(PortName.token_provider):
        return None  # ``PgDatabase`` refuses with ``postgres_auth_missing``
    changes: dict[str, Any] = {"options": {}} if hasattr(ctx, "options") else {}
    provider: Any = backends.create(PortName.token_provider, replace(ctx, **changes))
    return provider


def shared_database(ctx: BackendContext, backends: Backends) -> PgDatabase:
    """The database of the composition ``ctx.lifetime`` belongs to, built on first use.

    ``PortUnavailableError`` carries ``postgres_config`` for unusable settings and
    ``postgres_auth_missing`` when ``AUTH=token`` has no token provider.
    """
    lifetime = ctx.lifetime
    if lifetime is None:
        raise TypeError("a PostgreSQL port needs a ClientLifetime or the documents handle")
    with _guard:
        known = _databases.get(lifetime)
        db = None if known is None else known()
        if db is None:
            from neurosphere_adapters_postgres.pool import PgDatabase

            settings = _settings(ctx)
            provider = _token_provider(ctx, backends) if settings.auth == "token" else None
            if provider is not None:
                lifetime.register(provider)  # before the database, so it closes after it
            db = lifetime.register(PgDatabase(settings, token_provider=provider))
            _databases[lifetime] = ref(db)
    return db


def database_of(ctx: BackendContext, backends: Backends) -> PgDatabase:
    """The database a store factory binds: the ``documents`` handle's, else the shared one."""
    documents = getattr(ctx, "documents", None)
    if documents is None:
        return shared_database(ctx, backends)
    if not isinstance(documents, PgDocuments):
        raise TypeError("the documents handle was not built by the PostgreSQL backend")
    return documents.db
