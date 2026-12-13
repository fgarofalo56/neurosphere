"""The shared admin config checks on the in-memory twin, broken twins that must fail them, and the
pins between the PostgreSQL and the Cosmos row.
"""

from __future__ import annotations

import importlib.util
import sys
import uuid
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from neurosphere_adapters_postgres.foundation import admin_config as postgres_module
from neurosphere_contracts.admin.v1.admin_config_document import AdminConfigDocument
from neurosphere_core.admin import cosmos_store
from neurosphere_core.admin.store import InMemoryAdminConfigRepository
from neurosphere_core.errors import StaleVersionError

_CHECKS = Path(__file__).resolve().with_name("admin_config_checks.py")


def _load_checks() -> ModuleType:
    name = "conformance_admin_config_checks_memory"
    spec = importlib.util.spec_from_file_location(name, _CHECKS)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


checks: Any = _load_checks()


class IgnoresEtag(InMemoryAdminConfigRepository):
    """Broken: the storage write does not look at ``if_match``."""

    async def _replace(
        self, document: AdminConfigDocument, *, if_match: str
    ) -> AdminConfigDocument:
        return self._stamp(document)


class Overwrites(InMemoryAdminConfigRepository):
    """Broken: create replaces an existing document."""

    async def _insert(self, document: AdminConfigDocument) -> AdminConfigDocument:
        return self._stamp(document)


class IgnoresCustomer(InMemoryAdminConfigRepository):
    """Broken: a list returns the documents of every customer."""

    async def _scan(
        self, customer_id: str, kind: str, *, include_retired: bool, limit: int
    ) -> list[AdminConfigDocument]:
        return [d for (_, k, _), d in self._docs.items() if k == kind][:limit]


class BareEtag(InMemoryAdminConfigRepository):
    """Broken: the etag has no quotes, so the one the API sends is never the stored one."""

    def __init__(self, **options: Any) -> None:
        super().__init__(**options, etag_factory=lambda: uuid.uuid4().hex)


@pytest.mark.parametrize("name", sorted(checks.CHECKS))
async def test_admin_config_memory_passes(name: str) -> None:
    await checks.CHECKS[name](InMemoryAdminConfigRepository)


@pytest.mark.parametrize(
    ("broken", "name", "failing"),
    [
        (
            IgnoresEtag,
            "storage_decides_the_etag",
            "with pytest.raises(StaleVersionError) as caught: await store._replace(first,",
        ),
        (Overwrites, "create_only", "assert len(etags) == 1"),
        (
            Overwrites,
            "retired_is_final",
            "with pytest.raises(StaleVersionError) as caught: await store.create(",
        ),
        (
            IgnoresCustomer,
            "customers_and_kinds_are_isolated",
            'assert await store.list_by_kind(customer, "domain") == [mine]',
        ),
        (
            IgnoresCustomer,
            "list_order_limit_and_status",
            'assert _ids(await store.list_by_kind(customer, "domain")) == active',
        ),
        (BareEtag, "etag_survives_the_http_headers", "current = await store.replace("),
    ],
)
async def test_broken_admin_config_store_fails(broken: type[Any], name: str, failing: str) -> None:
    """The check fails, and at the statement that is there to catch this defect."""
    expected = (AssertionError, pytest.fail.Exception, StaleVersionError)
    with pytest.raises(expected) as caught:
        await checks.CHECKS[name](broken)
    function, code = checks.failing_code(caught)
    assert function == f"check_{name}"
    assert code.startswith(failing)


async def test_postgres_stores_the_cosmos_row() -> None:
    """The adapter may not import the Cosmos module, so its copies are compared here."""
    customer = checks.new_customer()
    document = await InMemoryAdminConfigRepository().create(
        customer,
        "system_setting",
        "mcp_server",
        checks.setting_body(),
        updated_by=checks.actor(customer),
    )
    assert postgres_module._DOC_TYPE == cosmos_store.ADMIN_CONFIG_DOC_TYPE
    assert postgres_module._item_id("domain", "a:b") == cosmos_store.cosmos_item_id("domain", "a:b")
    assert postgres_module._to_row(document) == cosmos_store._to_row(document)
