"""``PgDatabase``: the lazy owner of one ``asyncpg`` pool.

The API composition is synchronous, so a ``PgDatabase`` is built without a running loop. The pool
opens on first use and is then bound to that event loop; use from another loop raises
``RuntimeError``, because asyncpg connections cannot move between loops.

Every connection gets json and jsonb codecs, a ``search_path`` of exactly the configured schema, a
statement timeout, a limit on idle transactions (they hold row locks) and ``READ COMMITTED``. With
``AUTH=token`` the token provider is asked again for each new connection, so an expired token is
never reused.
"""

from __future__ import annotations

import asyncio
import json
import threading
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Any, Final, cast

import asyncpg
from asyncpg.pool import PoolConnectionProxy
from neurosphere_core.errors import DependencyTransientError, NeuroSphereError
from neurosphere_core.platform.errors import PortUnavailableError
from neurosphere_core.platform.ports.tokens import TokenProvider

from neurosphere_adapters_postgres.errors import (
    REASON_AUTH_MISSING,
    REASON_UNAVAILABLE,
    translating_pg,
)
from neurosphere_adapters_postgres.settings import PostgresSettings

__all__ = ["PgConnection", "PgDatabase", "create_pool"]

#: What ``PgDatabase.connection()`` yields.
PgConnection = PoolConnectionProxy

CONNECT_TIMEOUT_SECONDS: Final = 10.0
ACQUIRE_TIMEOUT_SECONDS: Final = 15.0
CLOSE_TIMEOUT_SECONDS: Final = 10.0
IDLE_TRANSACTION_TIMEOUT_MS: Final = 60_000
#: The client gives up this long after the server should already have cancelled the statement.
_CLIENT_TIMEOUT_MARGIN_SECONDS: Final = 5.0


async def _init_connection(connection: Any) -> None:
    for type_name in ("json", "jsonb"):
        await connection.set_type_codec(
            type_name, encoder=json.dumps, decoder=json.loads, schema="pg_catalog"
        )


def _credential_source(
    settings: PostgresSettings, token_provider: TokenProvider | None
) -> Callable[[], str | Awaitable[str]]:
    """What asyncpg calls for each new connection. Never a plain value in the pool arguments."""
    if settings.auth == "password" and settings.password is not None:
        return settings.password.get_secret_value
    if token_provider is None:
        raise PortUnavailableError(
            REASON_AUTH_MISSING, "AUTH=token needs a token provider and none is registered"
        )
    provider = token_provider

    async def fresh_token() -> str:
        try:
            access = await provider.get_token()
        except NeuroSphereError:
            raise
        except Exception:
            raise DependencyTransientError(
                "the database sign-in provider failed", reason=REASON_UNAVAILABLE
            ) from None
        return access.token.get_secret_value()

    return fresh_token


async def create_pool(
    settings: PostgresSettings, *, token_provider: TokenProvider | None = None
) -> asyncpg.Pool:
    """A pool on the running loop. It opens no connection until the first acquire.

    Most callers want :class:`PgDatabase`, which owns the pool, the loop check and translation.
    """
    credential = _credential_source(settings, token_provider)
    with translating_pg():
        pool = await asyncpg.create_pool(
            host=settings.host,
            port=settings.port,
            database=settings.database,
            user=settings.user,
            password=credential,
            ssl=settings.sslmode,
            min_size=0,
            max_size=settings.pool_max,
            timeout=CONNECT_TIMEOUT_SECONDS,
            command_timeout=settings.statement_timeout_ms / 1000 + _CLIENT_TIMEOUT_MARGIN_SECONDS,
            init=_init_connection,
            server_settings={
                "application_name": "neurosphere",
                "search_path": settings.db_schema,
                "statement_timeout": str(settings.statement_timeout_ms),
                "idle_in_transaction_session_timeout": str(IDLE_TRANSACTION_TIMEOUT_MS),
                "default_transaction_isolation": "read committed",
            },
        )
    return cast(asyncpg.Pool, pool)


class PgDatabase:
    """One lazily opened pool. Register it on ``ClientLifetime``; ``close`` is idempotent."""

    def __init__(
        self, settings: PostgresSettings, *, token_provider: TokenProvider | None = None
    ) -> None:
        _credential_source(settings, token_provider)  # postgres_auth_missing at construction
        self._settings = settings
        self._token_provider = token_provider
        self._guard = threading.Lock()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._lock: asyncio.Lock | None = None
        self._pool: asyncpg.Pool | None = None
        self._closed = False

    def __repr__(self) -> str:
        return f"PgDatabase(schema={self._settings.db_schema!r}, open={self._pool is not None})"

    @property
    def settings(self) -> PostgresSettings:
        return self._settings

    @property
    def schema(self) -> str:
        return self._settings.db_schema

    @property
    def loop(self) -> asyncio.AbstractEventLoop | None:
        """The loop the pool is bound to, once something has used it."""
        return self._loop

    def _loop_lock(self) -> asyncio.Lock:
        """The open/close lock of the loop this object is bound to (bound on first use)."""
        running = asyncio.get_running_loop()
        with self._guard:
            if self._loop is None or self._lock is None:
                self._loop, self._lock = running, asyncio.Lock()
            if self._loop is not running:
                raise RuntimeError(
                    "this PgDatabase is bound to another event loop; create one per loop"
                )
            return self._lock

    async def _open(self) -> asyncpg.Pool:
        async with self._loop_lock():
            if self._closed:
                raise DependencyTransientError(
                    "the database pool is closed", reason=REASON_UNAVAILABLE
                )
            if self._pool is None:
                self._pool = await create_pool(self._settings, token_provider=self._token_provider)
            return self._pool

    @asynccontextmanager
    async def connection(self) -> AsyncIterator[PgConnection]:
        """One pooled connection. Database errors raised in the block leave it translated.

        For fixed, parameterised statements only. Document tables go through ``PgCollection``,
        which is what guarantees the partition predicate.
        """
        pool = await self._open()
        with translating_pg():
            async with pool.acquire(timeout=ACQUIRE_TIMEOUT_SECONDS) as connection:
                yield cast(PgConnection, connection)

    async def close(self) -> None:
        """Wait briefly for borrowed connections, then close or terminate. Safe to repeat."""
        with self._guard:
            if self._pool is None and self._lock is None:
                self._closed = True
                return
        async with self._loop_lock():
            self._closed = True
            pool, self._pool = self._pool, None
            if pool is None:
                return
            try:
                # On timeout or any other failure asyncpg terminates the pool itself.
                await asyncio.wait_for(pool.close(), timeout=CLOSE_TIMEOUT_SECONDS)
            except (OSError, asyncpg.PostgresError, asyncpg.InterfaceError):
                pool.terminate()
