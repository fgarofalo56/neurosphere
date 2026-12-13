"""``PgDatabase`` without a server: lazy open, loop binding, credentials and close."""

from __future__ import annotations

import asyncio
import socket
from pathlib import Path
from typing import Any

import asyncpg
import pytest
from neurosphere_adapters_postgres.pool import PgDatabase, create_pool
from neurosphere_adapters_postgres.settings import PostgresSettings
from neurosphere_core.clients.lifetime import ClientLifetime
from neurosphere_core.errors import DependencyTransientError
from neurosphere_core.platform.errors import PortUnavailableError
from neurosphere_core.platform.ports.tokens import AccessToken
from pydantic import SecretStr


def _token_settings() -> PostgresSettings:
    return PostgresSettings(environment="prod", host="db.internal", database="d", user="u")


def _local_settings(port: int = 5432) -> PostgresSettings:
    return PostgresSettings(
        environment="local",
        host="127.0.0.1",
        port=port,
        database="d",
        user="ns_marker_user",
        auth="password",
        password=SecretStr("ns-marker-pw"),
        db_schema="ns_one",
    )


class CountingTokens:
    def __init__(self, error: Exception | None = None) -> None:
        self.calls = 0
        self._error = error

    async def get_token(self, *scopes: str) -> AccessToken:
        assert scopes == ()
        if self._error is not None:
            raise self._error
        self.calls += 1
        return AccessToken(token=SecretStr(f"token-{self.calls}"), expires_on=0)

    async def close(self) -> None:
        return None


class FakePool:
    def __init__(self, **kwargs: Any) -> None:
        self.kwargs = kwargs
        self.closed = 0

    async def close(self) -> None:
        self.closed += 1

    def terminate(self) -> None:
        self.closed += 1


@pytest.fixture
def opened(monkeypatch: pytest.MonkeyPatch) -> list[FakePool]:
    pools: list[FakePool] = []

    async def fake_create_pool(**kwargs: Any) -> FakePool:
        await asyncio.sleep(0)  # let a concurrent opener in, if the lock were missing
        pools.append(FakePool(**kwargs))
        return pools[-1]

    monkeypatch.setattr(asyncpg, "create_pool", fake_create_pool)
    return pools


async def test_token_auth_without_a_provider_is_refused() -> None:
    with pytest.raises(PortUnavailableError) as caught:
        await create_pool(_token_settings())
    assert caught.value.reason == "postgres_auth_missing"
    with pytest.raises(PortUnavailableError):
        PgDatabase(_token_settings())


async def test_each_new_connection_asks_for_a_fresh_token(opened: list[FakePool]) -> None:
    tokens = CountingTokens()
    await create_pool(_token_settings(), token_provider=tokens)
    assert tokens.calls == 0
    credential = opened[0].kwargs["password"]
    assert [await credential(), await credential()] == ["token-1", "token-2"]
    assert opened[0].kwargs["ssl"] == "verify-full"


async def test_token_provider_failure_is_transient_and_silent(opened: list[FakePool]) -> None:
    provider = CountingTokens(RuntimeError("bearer ns-marker-pw"))
    await create_pool(_token_settings(), token_provider=provider)
    with pytest.raises(DependencyTransientError) as caught:
        await opened[0].kwargs["password"]()
    assert caught.value.reason == "postgres_unavailable"
    assert "ns-marker-pw" not in str(caught.value)


async def test_connection_settings(opened: list[FakePool]) -> None:
    await create_pool(_local_settings())
    kwargs = opened[0].kwargs
    assert "ns-marker-pw" not in repr(kwargs)
    assert kwargs["password"]() == "ns-marker-pw"
    assert kwargs["min_size"] == 0
    server = kwargs["server_settings"]
    assert server["search_path"] == "ns_one"
    assert server["statement_timeout"] == "15000"
    assert server["default_transaction_isolation"] == "read committed"


def test_construction_needs_no_loop_and_hides_the_password() -> None:
    db = PgDatabase(_local_settings())
    assert "ns-marker-pw" not in repr(db)
    assert db.schema == "ns_one"


async def test_first_use_opens_one_pool(opened: list[FakePool]) -> None:
    db = PgDatabase(_local_settings())
    assert opened == []
    pools = await asyncio.gather(*(db._open() for _ in range(10)))
    assert len(opened) == 1
    assert all(pool is pools[0] for pool in pools)


async def _open(db: PgDatabase) -> None:
    await db._open()


def test_another_event_loop_is_refused(opened: list[FakePool]) -> None:
    db = PgDatabase(_local_settings())
    asyncio.run(_open(db))
    with pytest.raises(RuntimeError, match="another event loop"):
        asyncio.run(_open(db))
    assert len(opened) == 1


async def test_close_is_idempotent_and_final(opened: list[FakePool]) -> None:
    db = PgDatabase(_local_settings())
    lifetime = ClientLifetime()
    lifetime.register(db)
    await db._open()
    await db.close()
    await lifetime.aclose()
    assert opened[0].closed == 1
    with pytest.raises(DependencyTransientError) as caught:
        await db._open()
    assert caught.value.reason == "postgres_unavailable"


async def test_close_before_first_use(opened: list[FakePool]) -> None:
    db = PgDatabase(_local_settings())
    await db.close()
    await db.close()
    with pytest.raises(DependencyTransientError):
        await db._open()
    assert opened == []


async def test_missing_ca_file_is_a_configuration_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """``verify-full`` without a CA file fails before any network use; retrying cannot help."""
    monkeypatch.delenv("PGSSLROOTCERT", raising=False)
    # A developer machine may have a CA file in the default place.
    monkeypatch.setattr(
        "asyncpg.connect_utils._dot_postgresql_path",
        lambda name: tmp_path / "ns-marker-home" / name,
    )
    db = PgDatabase(_local_settings().model_copy(update={"sslmode": "verify-full"}))
    with pytest.raises(PortUnavailableError) as caught:
        async with db.connection():
            pytest.fail("connected without a CA file")
    await db.close()
    assert caught.value.reason == "postgres_config"
    assert "ns-marker-home" not in f"{caught.value} {caught.value!r}"


async def test_unreachable_server_is_transient_and_names_nothing() -> None:
    with socket.socket() as probe:  # a port that was free a moment ago
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    db = PgDatabase(_local_settings(port))
    with pytest.raises(DependencyTransientError) as caught:
        async with db.connection():
            pytest.fail("connected to a closed port")
    await db.close()
    assert caught.value.reason == "postgres_unavailable"
    for part in (str(port), "127.0.0.1", "ns_marker_user", "ns-marker-pw"):
        assert part not in f"{caught.value} {caught.value!r}"
