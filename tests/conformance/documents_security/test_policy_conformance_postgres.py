"""Policy and policy administration on PostgreSQL (PRP-89 item 3): the shared checks, then what
only a real transaction can show: rollback, head contention, outages and tampered rows.
"""

from __future__ import annotations

import asyncio
import importlib
import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from neurosphere_adapters_postgres.collection import PgCollection, PgTransaction, Statement
from neurosphere_adapters_postgres.foundation.policy import (
    MAX_HEAD_ATTEMPTS,
    PostgresPolicyAdminRepository,
    PostgresPolicyRepository,
)
from neurosphere_adapters_postgres.pool import PgDatabase
from neurosphere_adapters_postgres.schema import apply_migrations
from neurosphere_adapters_postgres.settings import PostgresSettings
from neurosphere_core.auth.scope.policy import PolicyHead
from neurosphere_core.errors import DependencyTransientError, InvalidSchemaError, StaleVersionError
from pydantic import SecretStr

pytestmark = pytest.mark.portable

_ADMIN_TESTS = Path(__file__).resolve().parents[3] / "packages/core/tests/admin"


def _load(name: str, path: Path, *, package: bool = False) -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        name, path, submodule_search_locations=[str(path.parent)] if package else None
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


checks: Any = _load(
    "conformance_policy_checks_postgres", Path(__file__).resolve().with_name("policy_checks.py")
)


@pytest.fixture
def admin(pg_database: PgDatabase) -> PostgresPolicyAdminRepository:
    return PostgresPolicyAdminRepository(pg_database)


@pytest.fixture
def reader(pg_database: PgDatabase) -> PostgresPolicyRepository:
    return PostgresPolicyRepository(pg_database)


@pytest.fixture
def rows(pg_database: PgDatabase) -> PgCollection:
    """The table itself, to seed and compare what is stored."""
    return PgCollection(pg_database, "policy", fields=("id",))


@pytest.mark.parametrize("name", sorted(checks.CHECKS))
async def test_postgres_passes(
    name: str, admin: PostgresPolicyAdminRepository, reader: PostgresPolicyRepository
) -> None:
    await checks.CHECKS[name](admin, reader)


async def test_the_cosmos_integration_tests_pass_unchanged(
    pg_scratch_database: PgDatabase,
) -> None:
    """``test_policy_admin_cosmos.py`` takes its repositories from a fixture: hand it ours."""
    await apply_migrations(pg_scratch_database)
    _load("conformance_core_admin_tests", _ADMIN_TESTS / "__init__.py", package=True)
    module: Any = importlib.import_module("conformance_core_admin_tests.test_policy_admin_cosmos")
    repos = (
        PostgresPolicyAdminRepository(pg_scratch_database),
        PostgresPolicyRepository(pg_scratch_database),
    )
    for test in (
        module.test_batch_writes_principal_and_head_together,
        module.test_list_principals_reads_one_partition,
    ):
        async with pg_scratch_database.connection() as connection:
            await connection.execute('DELETE FROM "policy"')
        await test(repos)


# --------------------------------------------------------------------------- atomicity


async def _snapshot(rows: PgCollection, customer: str, document_id: str) -> tuple[Any, Any]:
    """Principal and head as stored, ETags included."""
    partition = {"customer_id": customer}
    return await rows.get(partition, document_id), await rows.get(partition, "policy-head")


@pytest.mark.parametrize("fault", ["connection_error", "server_kill", "cancel"])
@pytest.mark.parametrize("existing", [False, True], ids=["first_write", "update"])
async def test_a_fault_between_the_statements_leaves_both_rows(
    admin: PostgresPolicyAdminRepository,
    rows: PgCollection,
    pg_database: PgDatabase,
    monkeypatch: pytest.MonkeyPatch,
    fault: str,
    existing: bool,
) -> None:
    customer = checks.new_customer()
    policy = checks.new_policy(customer, "finance")
    etag = await admin.put_principal_policy(policy, if_match=None) if existing else None
    before = await _snapshot(rows, customer, policy.id)
    assert (before[0] is not None) is existing
    assert (before[1] is not None) is existing

    run = PgTransaction._fetch
    statements: list[Statement] = []

    async def faulty(self: PgTransaction, statement: Statement) -> list[Any]:
        statements.append(statement)
        if len(statements) == 2:
            if fault == "connection_error":
                raise ConnectionResetError("injected")
            if fault == "cancel":
                raise asyncio.CancelledError
            pid = self._connection.get_server_pid()
            async with pg_database.connection() as other:
                await other.execute("SELECT pg_terminate_backend($1)", pid)
        result = await run(self, statement)
        if len(statements) == 1:
            assert result  # the principal really was written inside the transaction
        return result

    monkeypatch.setattr(PgTransaction, "_fetch", faulty)
    changed = checks.new_policy(customer, "hr", principal=policy.principal_id)
    if fault == "cancel":
        with pytest.raises(asyncio.CancelledError):
            await admin.put_principal_policy(changed, if_match=etag)
    else:
        with pytest.raises(DependencyTransientError) as caught:
            await admin.put_principal_policy(changed, if_match=etag)
        assert caught.value.reason == "policy_store_unavailable"
    monkeypatch.undo()

    assert len(statements) == 2  # an outage is not retried
    assert await _snapshot(rows, customer, policy.id) == before
    await admin.put_principal_policy(changed, if_match=etag)  # and nothing stays locked


# --------------------------------------------------------------------------- contention


def _rival_after_each_head_read(
    admin: PostgresPolicyAdminRepository, rival: PostgresPolicyAdminRepository, times: int
) -> list[int]:
    """Let another writer bump the head right after ``admin`` read it, ``times`` times."""
    reads: list[int] = []
    read_head = admin._head

    async def racing(customer_id: str) -> tuple[PolicyHead | None, str | None]:
        found = await read_head(customer_id)
        reads.append(1)
        if len(reads) <= times:
            await rival.put_principal_policy(checks.new_policy(customer_id), if_match=None)
        return found

    admin._head = racing  # type: ignore[method-assign]
    return reads


@pytest.mark.parametrize("existing_head", [False, True])
async def test_a_moved_head_is_retried_within_the_budget(
    admin: PostgresPolicyAdminRepository,
    reader: PostgresPolicyRepository,
    pg_database: PgDatabase,
    existing_head: bool,
) -> None:
    customer = checks.new_customer()
    rival = PostgresPolicyAdminRepository(pg_database)
    if existing_head:
        await rival.put_principal_policy(checks.new_policy(customer), if_match=None)
    reads = _rival_after_each_head_read(admin, rival, MAX_HEAD_ATTEMPTS - 1)
    policy = checks.new_policy(customer, "finance")
    etag = await admin.put_principal_policy(policy, if_match=None)
    assert len(reads) == MAX_HEAD_ATTEMPTS
    assert await rival.get_with_etag(customer, policy.principal_id) == (policy, etag)
    writes = MAX_HEAD_ATTEMPTS + (1 if existing_head else 0)
    assert await checks.version(reader, customer) == f"admin-{writes}"


async def test_a_head_that_keeps_moving_is_contended(
    admin: PostgresPolicyAdminRepository,
    reader: PostgresPolicyRepository,
    pg_database: PgDatabase,
) -> None:
    customer = checks.new_customer()
    rival = PostgresPolicyAdminRepository(pg_database)
    reads = _rival_after_each_head_read(admin, rival, 100)
    policy = checks.new_policy(customer, "finance")
    with pytest.raises(StaleVersionError) as caught:
        await admin.put_principal_policy(policy, if_match=None)
    assert caught.value.reason == "policy_head_contended"
    assert len(reads) == MAX_HEAD_ATTEMPTS
    assert await rival.get_with_etag(customer, policy.principal_id) is None
    assert await checks.version(reader, customer) == f"admin-{MAX_HEAD_ATTEMPTS}"  # rivals only


async def test_a_stale_principal_is_not_retried(
    admin: PostgresPolicyAdminRepository, pg_database: PgDatabase
) -> None:
    """Also when the head moved at the same time: the principal decides first."""
    customer = checks.new_customer()
    policy = checks.new_policy(customer, "finance")
    await admin.put_principal_policy(policy, if_match=None)
    reads = _rival_after_each_head_read(admin, PostgresPolicyAdminRepository(pg_database), 100)
    with pytest.raises(StaleVersionError) as caught:
        await admin.put_principal_policy(policy, if_match="stale")
    assert caught.value.reason == "policy_modified"
    assert len(reads) == 1


async def test_many_writers_move_the_head_strictly_forward(
    admin: PostgresPolicyAdminRepository, reader: PostgresPolicyRepository
) -> None:
    customer = checks.new_customer()
    writers = 20
    seen: list[int] = []
    done = asyncio.Event()

    async def watch() -> None:
        while not done.is_set():
            version = await checks.version(reader, customer)
            seen.append(0 if version is None else int(version.removeprefix("admin-")))

    watcher = asyncio.create_task(watch())
    policies = [checks.new_policy(customer, "finance") for _ in range(writers)]
    try:
        await asyncio.gather(*(checks.put_until_written(admin, p) for p in policies))
    finally:
        done.set()
        await watcher
    assert seen == sorted(seen)
    assert await checks.version(reader, customer) == f"admin-{writers}"
    assert len(await admin.list_principals(customer)) == writers


# --------------------------------------------------------------------------- stored documents


async def test_a_version_that_cannot_advance_writes_nothing(
    admin: PostgresPolicyAdminRepository, rows: PgCollection
) -> None:
    customer = checks.new_customer()
    head = PolicyHead(customer_id=customer, policy_version="x" * 64)
    await rows.insert({"customer_id": customer}, head.model_dump(mode="json"))
    policy = checks.new_policy(customer)
    before = await _snapshot(rows, customer, policy.id)
    with pytest.raises(InvalidSchemaError) as caught:
        await admin.put_principal_policy(policy, if_match=None)
    assert caught.value.reason == "policy_version_exhausted"
    assert await _snapshot(rows, customer, policy.id) == before


async def test_invalid_documents_are_refused_not_empty(
    admin: PostgresPolicyAdminRepository,
    reader: PostgresPolicyRepository,
    rows: PgCollection,
) -> None:
    customer = checks.new_customer()
    partition = {"customer_id": customer}
    policy = checks.new_policy(customer)
    await rows.insert(partition, {"id": "policy-head", **partition})
    await rows.insert(partition, {**policy.model_dump(mode="json"), "surprise": True})
    for call in (
        reader.get_policy_head(customer),
        reader.get_principal_policy(customer, policy.principal_id),
        admin.get_with_etag(customer, policy.principal_id),
        admin.list_principals(customer),
        admin.put_principal_policy(checks.new_policy(customer), if_match=None),
    ):
        with pytest.raises(DependencyTransientError) as caught:
            await call
        assert caught.value.reason == "policy_document_invalid"
        assert caught.value.status == 502


async def test_a_row_naming_another_customer_is_refused(
    admin: PostgresPolicyAdminRepository,
    reader: PostgresPolicyRepository,
    pg_database: PgDatabase,
) -> None:
    """The collection refuses to write such a row, so it is made by hand."""
    customer, other = checks.new_customer(), checks.new_customer()
    policy = checks.new_policy(customer)
    await admin.put_principal_policy(policy, if_match=None)
    async with pg_database.connection() as connection:
        await connection.execute(
            'UPDATE "policy" SET doc = doc || $2 WHERE customer_id = $1',
            customer,
            {"customer_id": other},
        )
    for call in (
        reader.get_policy_head(customer),
        reader.get_principal_policy(customer, policy.principal_id),
        admin.get_with_etag(customer, policy.principal_id),
        admin.list_principals(customer),
    ):
        with pytest.raises(DependencyTransientError) as caught:
            await call
        assert caught.value.reason == "policy_document_invalid"


# --------------------------------------------------------------------------- outages


@pytest.mark.parametrize(
    "change",
    [{"port": 1}, {"password": SecretStr("ns-wrong-marker")}, {"db_schema": "ns_test_absent"}],
    ids=["unreachable", "login_refused", "no_schema"],
)
async def test_an_unusable_database_is_an_outage(
    pg_settings: PostgresSettings, change: dict[str, Any]
) -> None:
    db = PgDatabase(pg_settings.model_copy(update=change))
    reader, admin = PostgresPolicyRepository(db), PostgresPolicyAdminRepository(db)
    policy = checks.new_policy("contoso")
    try:
        for call in (
            reader.get_policy_head("contoso"),
            reader.get_principal_policy("contoso", policy.principal_id),
            admin.get_with_etag("contoso", policy.principal_id),
            admin.list_principals("contoso"),
            admin.put_principal_policy(policy, if_match=None),
        ):
            with pytest.raises(DependencyTransientError) as caught:
                await call
            assert caught.value.reason == "policy_store_unavailable"
            assert caught.value.status == 503
            assert "ns-wrong-marker" not in f"{caught.value!r} {caught.value.__cause__!r}"
    finally:
        await db.close()
