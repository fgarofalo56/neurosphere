"""The Cosmos attestation documents on a fake container: partitions, SQL shape, error mapping."""

from __future__ import annotations

from typing import Any

import pytest
from azure.cosmos.exceptions import (
    CosmosAccessConditionFailedError,
    CosmosHttpResponseError,
    CosmosResourceExistsError,
    CosmosResourceNotFoundError,
)
from neurosphere_core.catalog.attestation.cosmos_store import (
    CosmosAttestationDocuments,
    attestation_stores_on_database,
)
from neurosphere_core.catalog.attestation.models import DOCUMENT_EXISTS, DOCUMENT_MODIFIED
from neurosphere_core.catalog.attestation.store import DocQuery
from neurosphere_core.errors import DependencyTransientError, RateLimitedError, StaleVersionError
from neurosphere_core.stores.containers import container_spec


class FakeContainer:
    def __init__(self) -> None:
        self.calls: list[tuple[str, Any]] = []
        self.fail: Exception | None = None

    async def read_item(self, item: str, partition_key: Any) -> dict[str, Any]:
        if self.fail:
            raise self.fail
        return {"id": item, "_etag": '"e1"', "_rid": "x"}

    async def create_item(self, body: dict[str, Any]) -> dict[str, Any]:
        if self.fail:
            raise self.fail
        return {**body, "_etag": '"e2"'}

    async def replace_item(self, item: str, body: dict[str, Any], **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("replace", kwargs))
        if self.fail:
            raise self.fail
        return {**body, "_etag": '"e3"'}

    def query_items(self, sql: str, **kwargs: Any) -> Any:
        self.calls.append(("query", (sql, kwargs)))

        async def rows() -> Any:
            yield {"id": "a", "_etag": '"e4"'}

        return rows()


class FakeDatabase:
    def __init__(self) -> None:
        self.names: list[str] = []

    def get_container_client(self, name: str) -> FakeContainer:
        self.names.append(name)
        return FakeContainer()


def test_the_stores_use_the_declared_containers() -> None:
    database = FakeDatabase()
    attestation_stores_on_database(database)
    assert sorted(database.names) == ["attestation_campaigns", "attestations"]
    for name in database.names:
        assert container_spec(name).partition_key_paths == ("/customer_id", "/domain_id")


async def test_queries_stay_in_one_partition_and_page_by_id() -> None:
    container = FakeContainer()
    docs = CosmosAttestationDocuments(container)  # type: ignore[arg-type]
    rows = await docs.query(
        "acme",
        "commercial:acme:catalog:domain:a",
        DocQuery(
            doc_type="attestation",
            equals={"status": "pending"},
            contains=("owner_person_ids", "p"),
            after_id="att-1",
        ),
    )
    assert rows == [({"id": "a"}, '"e4"')]
    sql, kwargs = container.calls[0][1]
    assert kwargs["partition_key"] == ["acme", "commercial:acme:catalog:domain:a"]
    assert "c.id > @after_id" in sql and "ARRAY_CONTAINS(c.owner_person_ids, @member)" in sql
    assert sql.count("ORDER BY") == 1
    with pytest.raises(ValueError):
        await docs.query("acme", "d", DocQuery(doc_type="x", order_by="bad field"))


@pytest.mark.parametrize(
    ("error", "expected", "reason"),
    [
        (CosmosResourceExistsError(), StaleVersionError, DOCUMENT_EXISTS),
        (CosmosHttpResponseError(status_code=429), RateLimitedError, None),
        (
            CosmosHttpResponseError(status_code=503),
            DependencyTransientError,
            "attestation_store_unavailable",
        ),
    ],
)
async def test_create_errors_are_mapped(
    error: Exception, expected: type, reason: str | None
) -> None:
    container = FakeContainer()
    container.fail = error
    with pytest.raises(expected) as caught:
        await CosmosAttestationDocuments(container).create(  # type: ignore[arg-type]
            {"id": "a", "customer_id": "acme", "domain_id": "d"}
        )
    if reason is not None:
        assert caught.value.reason == reason  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    "error", [CosmosAccessConditionFailedError(), CosmosResourceNotFoundError()]
)
async def test_a_failed_precondition_is_stale(error: Exception) -> None:
    container = FakeContainer()
    container.fail = error
    with pytest.raises(StaleVersionError) as caught:
        await CosmosAttestationDocuments(container).replace(  # type: ignore[arg-type]
            {"id": "a", "customer_id": "acme", "domain_id": "d"}, if_match='"e1"'
        )
    assert caught.value.reason == DOCUMENT_MODIFIED


def test_the_module_has_no_delete_call() -> None:
    import inspect

    from neurosphere_core.catalog.attestation import cosmos_store, store

    for module in (cosmos_store, store):
        assert "delete_item" not in inspect.getsource(module)
