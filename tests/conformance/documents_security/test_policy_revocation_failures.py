"""The PostgreSQL policy and revocation stores without a database: every failure is an outage, and
the constants copied from the Cosmos modules have not drifted.
"""

from __future__ import annotations

import ast
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import asyncpg
import pytest
from neurosphere_adapters_postgres.errors import SchemaDriftError, translating_pg
from neurosphere_adapters_postgres.foundation import policy as pg_policy
from neurosphere_adapters_postgres.foundation import revocation as pg_revocation
from neurosphere_adapters_postgres.pool import PgDatabase
from neurosphere_core.auth.revocation import (
    CachedRevocationChecker,
    RevocationEntry,
    RevocationStore,
    cosmos_store,
)
from neurosphere_core.auth.scope import cosmos_repository
from neurosphere_core.auth.scope.policy import PolicyRepository
from neurosphere_core.auth.scope.policy_admin import PolicyAdminRepository, empty_principal_policy
from neurosphere_core.auth.scope.policy_admin_cosmos import _HEAD_RETRIES, _PRINCIPAL_DOC_TYPE
from neurosphere_core.errors import DependencyTransientError, InternalError
from neurosphere_core.platform.errors import AlreadyExistsError, PortUnavailableError

PRINCIPAL = "commercial:contoso:entra:person:p-" + "0" * 64
NOW = datetime(2027, 1, 15, 8, tzinfo=UTC)

#: Raised by the driver (translated by the adapter) or by the adapter itself.
FAILURES: list[Exception] = [
    asyncpg.InsufficientPrivilegeError("permission denied for table policy"),
    asyncpg.InvalidPasswordError("password authentication failed"),
    asyncpg.InvalidAuthorizationSpecificationError("no such role"),
    asyncpg.UndefinedTableError("relation does not exist"),
    asyncpg.QueryCanceledError("statement timeout"),
    asyncpg.ReadOnlySQLTransactionError("read-only"),
    asyncpg.UniqueViolationError("duplicate key"),
    asyncpg.InterfaceError("pool is closing"),
    ConnectionRefusedError("refused"),
    TimeoutError(),
    RuntimeError("bound to another event loop"),
    SchemaDriftError("not migrated"),
    PortUnavailableError("postgres_config", "bad CA file"),
    InternalError("rejected", reason="postgres_error"),
]


class _BrokenDatabase:
    def __init__(self, error: Exception) -> None:
        self._error = error

    @asynccontextmanager
    async def connection(self) -> AsyncIterator[Any]:
        with translating_pg():
            raise self._error
        yield  # pragma: no cover - makes this a generator


def _db(error: Exception) -> PgDatabase:
    return cast(PgDatabase, _BrokenDatabase(error))


def test_the_stores_satisfy_the_protocols() -> None:
    db = _db(RuntimeError())
    assert isinstance(pg_policy.PostgresPolicyRepository(db), PolicyRepository)
    assert isinstance(pg_policy.PostgresPolicyAdminRepository(db), PolicyAdminRepository)
    assert isinstance(pg_revocation.PostgresRevocationStore(db), RevocationStore)


def test_constants_match_the_cosmos_stores() -> None:
    assert pg_policy.POLICY_CONTAINER == cosmos_repository.DEFAULT_POLICY_CONTAINER
    assert pg_policy.MAX_HEAD_ATTEMPTS == _HEAD_RETRIES
    assert pg_policy.PRINCIPAL_DOC_TYPE == _PRINCIPAL_DOC_TYPE
    assert pg_revocation.REVOCATION_CONTAINER == cosmos_store.DEFAULT_REVOCATION_CONTAINER
    assert pg_revocation.REVOCATION_DOC_TYPE == cosmos_store.REVOCATION_DOC_TYPE
    assert pg_revocation.MAX_PUT_ATTEMPTS == cosmos_store.MAX_PUT_ATTEMPTS


@pytest.mark.parametrize("module", [pg_policy, pg_revocation])
def test_the_modules_import_no_cosmos_module(module: Any) -> None:
    """Of their own. ``neurosphere_core.auth.*`` still loads one in its package ``__init__``."""
    tree = ast.parse(Path(module.__file__).read_text(encoding="utf-8"))
    names = [n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)]
    names += [a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names]
    assert names
    assert [n for n in names if "cosmos" in n or n.startswith(("azure", "neurosphere_api"))] == []
    package_imports = {"neurosphere_core.auth.scope", "neurosphere_core.auth.revocation"}
    assert package_imports.isdisjoint(names)


@pytest.mark.parametrize("error", FAILURES, ids=lambda e: type(e).__name__)
async def test_every_policy_failure_is_an_outage(error: Exception) -> None:
    reader = pg_policy.PostgresPolicyRepository(_db(error))
    admin = pg_policy.PostgresPolicyAdminRepository(_db(error))
    for call in (
        reader.get_policy_head("contoso"),
        reader.get_principal_policy("contoso", PRINCIPAL),
        admin.get_with_etag("contoso", PRINCIPAL),
        admin.list_principals("contoso"),
        admin.put_principal_policy(empty_principal_policy("contoso", PRINCIPAL), if_match=None),
    ):
        with pytest.raises(DependencyTransientError) as caught:
            await call
        assert caught.value.reason == "policy_store_unavailable"
        assert str(caught.value) == "policy store unavailable"


@pytest.mark.parametrize("error", FAILURES, ids=lambda e: type(e).__name__)
async def test_every_revocation_failure_is_an_outage(error: Exception) -> None:
    store = pg_revocation.PostgresRevocationStore(_db(error))
    entry = RevocationEntry(
        principal_id=PRINCIPAL, revoked_at=NOW, reason="test", revoked_by=PRINCIPAL
    )
    for call in (
        store.get(PRINCIPAL),
        store.put(entry),
        store.lift(PRINCIPAL, lifted_by=PRINCIPAL, lifted_at=NOW),
        CachedRevocationChecker(store).is_revoked(PRINCIPAL, NOW),
    ):
        with pytest.raises(DependencyTransientError) as caught:
            await call
        assert caught.value.reason == "revocation_store_unavailable"
        assert str(caught.value) == "revocation store unavailable"


async def test_a_write_failure_after_a_good_read_is_an_outage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Reads work, writes are refused: what a role with SELECT only sees."""
    refused = _db(asyncpg.InsufficientPrivilegeError("permission denied"))
    admin = pg_policy.PostgresPolicyAdminRepository(refused)
    store = pg_revocation.PostgresRevocationStore(refused)

    async def absent(*_: Any) -> None:
        return None

    monkeypatch.setattr(admin._rows, "get", absent)
    monkeypatch.setattr(store._rows, "get", absent)
    with pytest.raises(DependencyTransientError) as caught:
        await admin.put_principal_policy(
            empty_principal_policy("contoso", PRINCIPAL), if_match=None
        )
    assert caught.value.reason == "policy_store_unavailable"
    entry = RevocationEntry(
        principal_id=PRINCIPAL, revoked_at=NOW, reason="test", revoked_by=PRINCIPAL
    )
    with pytest.raises(DependencyTransientError) as caught:
        await store.put(entry)
    assert caught.value.reason == "revocation_store_unavailable"


async def test_a_create_conflict_is_a_conflict_not_an_outage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``AlreadyExistsError`` is handled like a stale write and stays bounded."""
    store = pg_revocation.PostgresRevocationStore(_db(RuntimeError()))
    attempts: list[int] = []

    async def absent(*_: Any) -> None:
        return None

    async def exists(*_: Any, **__: Any) -> None:
        attempts.append(1)
        raise AlreadyExistsError("exists")

    monkeypatch.setattr(store._rows, "get", absent)
    monkeypatch.setattr(store._rows, "insert", exists)
    entry = RevocationEntry(
        principal_id=PRINCIPAL, revoked_at=NOW, reason="test", revoked_by=PRINCIPAL
    )
    with pytest.raises(DependencyTransientError) as caught:
        await store.put(entry)
    assert caught.value.reason == "revocation_store_conflict"
    assert len(attempts) == pg_revocation.MAX_PUT_ATTEMPTS
