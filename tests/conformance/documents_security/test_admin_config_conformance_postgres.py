"""``PostgresAdminConfigRepository`` on a real database.

Fixtures: ``tests/conformance/conftest.py``.
"""

from __future__ import annotations

import importlib.util
import sys
from functools import partial
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from neurosphere_adapters_postgres.errors import SchemaDriftError
from neurosphere_adapters_postgres.foundation.admin_config import PostgresAdminConfigRepository
from neurosphere_adapters_postgres.pool import PgDatabase
from neurosphere_adapters_postgres.settings import PostgresSettings
from neurosphere_core.errors import DependencyTransientError, InvalidSchemaError

pytestmark = pytest.mark.portable

_CHECKS = Path(__file__).resolve().with_name("admin_config_checks.py")


def _load_checks() -> ModuleType:
    name = "conformance_admin_config_checks_postgres"
    spec = importlib.util.spec_from_file_location(name, _CHECKS)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


checks: Any = _load_checks()


@pytest.mark.parametrize("name", sorted(checks.CHECKS))
async def test_admin_config_postgres_passes(name: str, pg_database: PgDatabase) -> None:
    await checks.CHECKS[name](partial(PostgresAdminConfigRepository, pg_database))


@pytest.mark.parametrize(
    "change",
    [
        "jsonb_set(doc, '{document,customer_id}', '\"fabrikam\"')",
        "jsonb_set(doc, '{document,id}', '\"other\"')",
        "jsonb_set(doc, '{document,version}', '0')",
        "jsonb_set(doc, '{document}', '[]')",
        "jsonb_set(doc, '{customer_id}', '\"fabrikam\"')",
    ],
)
async def test_a_row_that_fails_validation_is_refused(pg_database: PgDatabase, change: str) -> None:
    store, customer = PostgresAdminConfigRepository(pg_database), checks.new_customer()
    await store.create(
        customer,
        "domain",
        "fin",
        checks.domain_body(customer),
        updated_by=checks.actor(customer),
    )
    async with pg_database.connection() as connection:
        await connection.execute(
            f"UPDATE admin_config SET doc = {change} WHERE customer_id = $1",
            customer,
        )
    for call in (store.get(customer, "domain", "fin"), store.list_by_kind(customer, "domain")):
        with pytest.raises(DependencyTransientError) as caught:
            await call
        assert (caught.value.reason, caught.value.status) == ("admin_config_document_invalid", 502)
        assert "fabrikam" not in str(caught.value)


@pytest.mark.parametrize("other_exists", [False, True])
async def test_a_document_in_the_row_of_another_id_is_refused(
    pg_database: PgDatabase, other_exists: bool
) -> None:
    """The document is valid in itself: only the ``id`` column shows that it was moved."""
    store, customer = PostgresAdminConfigRepository(pg_database), checks.new_customer()
    by = checks.actor(customer)
    body = checks.domain_body(customer)
    created = await store.create(customer, "domain", "fin", body, updated_by=by)
    setting = await store.create(
        customer, "system_setting", "mcp_server", checks.setting_body(), updated_by=by
    )
    async with pg_database.connection() as connection:
        await connection.execute(
            "UPDATE admin_config SET id = 'domain:moved'"
            " WHERE customer_id = $1 AND id = 'domain:fin'",
            customer,
        )
    if other_exists:
        await store.create(customer, "domain", "fin", body, updated_by=by)
    etag = created.etag.root
    for call in (
        store.get(customer, "domain", "moved"),
        store.list_by_kind(customer, "domain"),
        store.replace(customer, "domain", "moved", body, if_match=etag, updated_by=by),
        store.retire(customer, "domain", "moved", if_match=etag, updated_by=by),
    ):
        with pytest.raises(DependencyTransientError) as caught:
            await call
        assert (caught.value.reason, caught.value.status) == ("admin_config_document_invalid", 502)
    assert await store.list_by_kind(customer, "system_setting") == [setting]


async def test_database_failures_have_the_store_reason(
    pg_settings: PostgresSettings, pg_scratch_database: PgDatabase
) -> None:
    customer = checks.new_customer()
    closed = PgDatabase(pg_settings)
    await closed.close()
    for database, cause in (
        (closed, DependencyTransientError),
        (pg_scratch_database, SchemaDriftError),
    ):
        store = PostgresAdminConfigRepository(database)
        for call in (
            store.get(customer, "domain", "fin"),
            store.list_by_kind(customer, "domain"),
            store.create(
                customer,
                "domain",
                "fin",
                checks.domain_body(customer),
                updated_by=checks.actor(customer),
            ),
        ):
            with pytest.raises(DependencyTransientError) as caught:
                await call
            assert caught.value.reason == "admin_config_unavailable"
            assert isinstance(caught.value.__cause__, cause)


async def test_nul_in_a_text_is_refused_and_not_stored(pg_database: PgDatabase) -> None:
    """``jsonb`` cannot hold U+0000. Cosmos can, so this is a difference between the stores."""
    store, customer = PostgresAdminConfigRepository(pg_database), checks.new_customer()
    body = checks.domain_body(customer, "nul" + chr(0))
    with pytest.raises(InvalidSchemaError) as caught:
        await store.create(customer, "domain", "fin", body, updated_by=checks.actor(customer))
    assert "SQLSTATE" in str(caught.value)  # the database refused it, not the contract
    assert await store.get(customer, "domain", "fin") is None
