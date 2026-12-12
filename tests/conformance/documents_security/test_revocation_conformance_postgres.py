"""Revocation on PostgreSQL (PRP-89 item 3): the shared checks, then expiry against the sweeper,
bounded retries, tampered rows, and ``test_fail_closed.py`` with the PostgreSQL store.
"""

from __future__ import annotations

import asyncio
import importlib.util
import sys
from collections.abc import AsyncIterator
from datetime import timedelta
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from neurosphere_adapters_postgres.foundation.revocation import (
    MAX_PUT_ATTEMPTS,
    PostgresRevocationStore,
)
from neurosphere_adapters_postgres.pool import PgDatabase
from neurosphere_adapters_postgres.settings import PostgresSettings
from neurosphere_adapters_postgres.ttl import TtlSweeper
from neurosphere_core.auth.revocation import CachedRevocationChecker, RevocationEntry
from neurosphere_core.errors import DependencyTransientError, ForbiddenError
from pydantic import SecretStr

pytestmark = pytest.mark.portable

RETENTION = 120_000
_SCOPE_HELPERS = (
    Path(__file__).resolve().parents[3] / "packages/core/tests/auth/scope/scope_helpers.py"
)


def _load(name: str, path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


checks: Any = _load(
    "conformance_revocation_checks_postgres",
    Path(__file__).resolve().with_name("revocation_checks.py"),
)
scope_helpers: Any = _load("conformance_revocation_scope_helpers", _SCOPE_HELPERS)


@pytest.fixture
def store(pg_database: PgDatabase) -> PostgresRevocationStore:
    return PostgresRevocationStore(pg_database, retention_seconds=RETENTION)


@pytest.fixture
def world(store: PostgresRevocationStore, pg_database: PgDatabase) -> Any:
    async def elapse(principal_id: str, fraction: float) -> None:
        await _age(pg_database, principal_id, fraction * RETENTION)

    return checks.RevocationWorld(store=store, elapse=elapse)


async def _age(db: PgDatabase, principal_id: str, seconds: float) -> None:
    """Move the expiry back instead of waiting. An entry without an expiry keeps none."""
    async with db.connection() as connection:
        await connection.execute(
            'UPDATE "revocations" SET expires_at = expires_at - make_interval(secs => $2)'
            " WHERE principal_id = $1",
            principal_id,
            seconds,
        )


async def _raw_rows(db: PgDatabase, principal_id: str) -> list[Any]:
    async with db.connection() as connection:
        return await connection.fetch(
            "SELECT doc, extract(epoch FROM expires_at - now())::float8 AS remaining"
            ' FROM "revocations" WHERE principal_id = $1',
            principal_id,
        )


@pytest.mark.parametrize("name", sorted(checks.CHECKS))
async def test_postgres_passes(name: str, world: Any) -> None:
    await checks.CHECKS[name](world)


# --------------------------------------------------------------------------- expiry


async def test_the_row_carries_the_configured_retention(
    store: PostgresRevocationStore, pg_database: PgDatabase
) -> None:
    principal = checks.new_principal()
    await store.put(checks.revoked(principal))
    [row] = await _raw_rows(pg_database, principal)
    assert RETENTION - 60 < row["remaining"] <= RETENTION
    assert "mode" not in row["doc"]  # the document shape older code reads
    await store.put(checks.blocked(principal, 1))
    [row] = await _raw_rows(pg_database, principal)
    assert row["remaining"] is None
    assert row["doc"]["mode"] == "until_lifted"
    await store.lift(principal, lifted_by=checks.ADMIN, lifted_at=checks.at(9))
    [row] = await _raw_rows(pg_database, principal)
    assert RETENTION - 60 < row["remaining"] <= RETENTION


async def test_retention_runs_out_by_itself(pg_database: PgDatabase) -> None:
    store = PostgresRevocationStore(pg_database, retention_seconds=1)
    entry = checks.revoked(checks.new_principal())
    await store.put(entry)
    assert await store.get(entry.principal_id) == entry
    await asyncio.sleep(1.2)
    assert await store.get(entry.principal_id) is None


async def test_sweeper_removes_expired_entries_and_keeps_blocks(
    store: PostgresRevocationStore, pg_database: PgDatabase
) -> None:
    expired, blocked = checks.new_principal(), checks.new_principal()
    await store.put(checks.revoked(expired))
    await store.put(checks.revoked(blocked))
    await store.put(checks.blocked(blocked, 1))
    for principal in (expired, blocked):
        await _age(pg_database, principal, 2 * RETENTION)
    assert await store.get(expired) is None  # before any tick
    assert len(await _raw_rows(pg_database, expired)) == 1

    await TtlSweeper(pg_database).tick()
    assert await _raw_rows(pg_database, expired) == []
    found = await store.get(blocked)
    assert found is not None
    assert found.blocking


def test_a_retention_below_one_second_is_refused(pg_settings: PostgresSettings) -> None:
    with pytest.raises(ValueError, match="retention_seconds"):
        PostgresRevocationStore(PgDatabase(pg_settings), retention_seconds=0)


# --------------------------------------------------------------------------- bounded retries


def _rival_after_each_read(
    store: PostgresRevocationStore, rival: PostgresRevocationStore, entries: list[RevocationEntry]
) -> list[int]:
    """Let another writer store the next of ``entries`` right after each read of ``store``."""
    reads: list[int] = []
    read = store._read

    async def racing(principal_id: str) -> tuple[RevocationEntry, str] | None:
        found = await read(principal_id)
        reads.append(1)
        if entries:
            await rival.put(entries.pop(0))
        return found

    store._read = racing  # type: ignore[method-assign]
    return reads


async def test_put_gives_up_after_its_attempts(
    store: PostgresRevocationStore, pg_database: PgDatabase
) -> None:
    principal = checks.new_principal()
    rival = PostgresRevocationStore(pg_database)
    entries = [checks.revoked(principal, n) for n in range(MAX_PUT_ATTEMPTS)]
    reads = _rival_after_each_read(store, rival, list(entries))
    with pytest.raises(DependencyTransientError) as caught:
        await store.put(checks.revoked(principal, 100))
    assert caught.value.reason == "revocation_store_conflict"
    assert len(reads) == MAX_PUT_ATTEMPTS
    assert await rival.get(principal) == entries[-1]


async def test_put_decides_again_after_a_conflict(
    store: PostgresRevocationStore, pg_database: PgDatabase
) -> None:
    """A block that lands between the read and the write is not overwritten."""
    principal = checks.new_principal()
    block = checks.blocked(principal)
    _rival_after_each_read(store, PostgresRevocationStore(pg_database), [block])
    assert await store.put(checks.revoked(principal, 100)) == block
    assert await store.get(principal) == block


async def test_lift_decides_again_and_gives_up_after_its_attempts(
    store: PostgresRevocationStore, pg_database: PgDatabase
) -> None:
    principal = checks.new_principal()
    rival = PostgresRevocationStore(pg_database)
    await rival.put(checks.blocked(principal))
    newer = [checks.blocked(principal, n + 1) for n in range(MAX_PUT_ATTEMPTS)]
    reads = _rival_after_each_read(store, rival, list(newer))
    with pytest.raises(DependencyTransientError) as caught:
        await store.lift(principal, lifted_by=checks.ADMIN, lifted_at=checks.at(99))
    assert caught.value.reason == "revocation_store_conflict"
    assert len(reads) == MAX_PUT_ATTEMPTS
    assert await rival.get(principal) == newer[-1]
    lifted = await store.lift(principal, lifted_by=checks.ADMIN, lifted_at=checks.at(99))
    assert lifted.revoked_at == newer[-1].revoked_at


# --------------------------------------------------------------------------- fail closed


@pytest.mark.parametrize(
    "patch",
    [
        {"revoked_at": "not-a-time"},
        {"surprise": True},
        {"principal_id": "commercial:contoso:entra:person:p-" + "0" * 64},
    ],
    ids=["bad_time", "unknown_field", "another_principal"],
)
async def test_an_invalid_entry_is_refused(
    store: PostgresRevocationStore, pg_database: PgDatabase, patch: dict[str, Any]
) -> None:
    principal = checks.new_principal()
    await store.put(checks.blocked(principal))
    async with pg_database.connection() as connection:
        await connection.execute(
            'UPDATE "revocations" SET doc = doc || $2 WHERE principal_id = $1', principal, patch
        )
    for call in (
        store.get(principal),
        store.put(checks.blocked(principal, 5)),
        store.lift(principal, lifted_by=checks.ADMIN, lifted_at=checks.at(9)),
        CachedRevocationChecker(store).is_revoked(principal, checks.at(0)),
    ):
        with pytest.raises(DependencyTransientError) as caught:
            await call
        assert caught.value.reason == "revocation_entry_invalid"
        assert caught.value.status == 502


@pytest.fixture(
    params=[
        {"port": 1},
        {"password": SecretStr("ns-wrong-marker")},
        {"db_schema": "ns_test_absent"},
    ],
    ids=["unreachable", "login_refused", "no_schema"],
)
async def unusable(
    request: pytest.FixtureRequest, pg_settings: PostgresSettings
) -> AsyncIterator[PostgresRevocationStore]:
    db = PgDatabase(pg_settings.model_copy(update=request.param))
    try:
        yield PostgresRevocationStore(db)
    finally:
        await db.close()


async def test_an_unusable_database_is_an_outage(unusable: PostgresRevocationStore) -> None:
    principal = checks.new_principal()
    for call in (
        unusable.get(principal),
        unusable.put(checks.blocked(principal)),
        unusable.lift(principal, lifted_by=checks.ADMIN, lifted_at=checks.at(9)),
        CachedRevocationChecker(unusable).is_revoked(principal, checks.at(0)),
    ):
        with pytest.raises(DependencyTransientError) as caught:
            await call
        assert caught.value.reason == "revocation_store_unavailable"
        assert caught.value.status == 503
        assert "ns-wrong-marker" not in f"{caught.value!r} {caught.value.__cause__!r}"


async def test_derivation_with_an_unusable_database_is_503(
    unusable: PostgresRevocationStore,
) -> None:
    clock = scope_helpers.FakeClock()
    deriver = scope_helpers.make_deriver(
        scope_helpers.make_repo(scope_helpers.principal_policy()),
        clock=clock,
        revocation_checker=CachedRevocationChecker(unusable, clock=clock),
    )
    with pytest.raises(DependencyTransientError) as caught:
        await deriver.from_verified_claims(scope_helpers.make_claims())
    assert caught.value.status == 503


class _Switchable:
    """Reads the healthy store until ``down`` is set, then the one without a database."""

    def __init__(self, healthy: PostgresRevocationStore, broken: PostgresRevocationStore) -> None:
        self._healthy = healthy
        self._broken = broken
        self.down = False

    async def get(self, principal_id: str) -> RevocationEntry | None:
        return await (self._broken if self.down else self._healthy).get(principal_id)


async def test_an_outage_never_extends_or_flips_an_answer(
    store: PostgresRevocationStore, unusable: PostgresRevocationStore
) -> None:
    clock = scope_helpers.FakeClock()
    reader = _Switchable(store, unusable)
    checker = CachedRevocationChecker(reader, ttl_seconds=30, clock=clock)
    principal = checks.new_principal()
    issued = clock.datetime() - timedelta(minutes=1)
    assert await checker.is_revoked(principal, issued) is False
    reader.down = True
    clock.advance(29)
    assert await checker.is_revoked(principal, issued) is False  # cached, not yet expired
    for seconds in (1, 1):
        clock.advance(seconds)
        with pytest.raises(DependencyTransientError):
            await checker.is_revoked(principal, issued)
    reader.down = False
    entry = checks.revoked(principal).model_copy(update={"revoked_at": clock.datetime()})
    await store.put(entry)
    assert await checker.is_revoked(principal, issued) is True


async def test_a_revoked_principal_is_denied_then_503_never_allowed(
    store: PostgresRevocationStore, unusable: PostgresRevocationStore
) -> None:
    clock = scope_helpers.FakeClock()
    reader = _Switchable(store, unusable)
    deriver = scope_helpers.make_deriver(
        scope_helpers.make_repo(scope_helpers.principal_policy()),
        clock=clock,
        revocation_checker=CachedRevocationChecker(reader, ttl_seconds=10, clock=clock),
    )
    block = checks.blocked(scope_helpers.principal_id_for())
    await store.put(block)
    with pytest.raises(ForbiddenError) as denied:
        await deriver.from_verified_claims(scope_helpers.make_claims())
    assert denied.value.reason == "principal_revoked"
    reader.down = True
    clock.advance(10)
    with pytest.raises(DependencyTransientError):
        await deriver.from_verified_claims(scope_helpers.make_claims())
