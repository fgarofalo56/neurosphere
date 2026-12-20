"""The Cosmos risk documents on a fake container: partition keys, SQL shape, error mapping."""

from __future__ import annotations

from typing import Any

import pytest
from azure.cosmos.exceptions import (
    CosmosAccessConditionFailedError,
    CosmosHttpResponseError,
    CosmosResourceExistsError,
    CosmosResourceNotFoundError,
)
from neurosphere_core.errors import DependencyTransientError, RateLimitedError, StaleVersionError
from neurosphere_core.risk.cosmos_store import (
    CosmosRiskDocuments,
    risk_stores_on_database,
)
from neurosphere_core.risk.store import DOCUMENT_EXISTS, DOCUMENT_MODIFIED, Query
from neurosphere_core.stores.containers import container_spec


class FakeContainer:
    def __init__(self) -> None:
        self.calls: list[tuple[str, Any]] = []
        self.fail: Exception | None = None

    async def read_item(self, item: str, partition_key: Any) -> dict[str, Any]:
        self.calls.append(("read", partition_key))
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
    risk_stores_on_database(database)
    assert database.names == ["ai_systems", "risk_determinations", "impact_assessments"]
    for name in database.names:
        assert container_spec(name).partition_key_paths == ("/customer_id", "/domain_id")


async def test_reads_and_queries_stay_in_one_partition() -> None:
    container = FakeContainer()
    docs = CosmosRiskDocuments(container)  # type: ignore[arg-type]
    row = await docs.read("acme", "commercial:acme:catalog:domain:a", "sys")
    assert row == ({"id": "sys"}, '"e1"')
    rows = await docs.query(
        "acme",
        "commercial:acme:catalog:domain:a",
        Query(doc_type="ai_system", equals={"status": "draft"}, contains=("member_ids", "m")),
    )
    assert rows == [({"id": "a"}, '"e4"')]
    sql, kwargs = next(c[1] for c in container.calls if c[0] == "query")
    assert kwargs["partition_key"] == ["acme", "commercial:acme:catalog:domain:a"]
    assert "ARRAY_CONTAINS(c.member_ids, @member)" in sql
    assert sql.count("ORDER BY") == 1
    with pytest.raises(ValueError):
        await docs.query("acme", "d", Query(doc_type="x", order_by="bad field"))


@pytest.mark.parametrize(
    ("error", "expected", "reason"),
    [
        (CosmosResourceExistsError(), StaleVersionError, DOCUMENT_EXISTS),
        (CosmosHttpResponseError(status_code=429), RateLimitedError, None),
        (
            CosmosHttpResponseError(status_code=503),
            DependencyTransientError,
            "risk_store_unavailable",
        ),
    ],
)
async def test_create_errors_are_mapped(
    error: Exception, expected: type, reason: str | None
) -> None:
    container = FakeContainer()
    container.fail = error
    with pytest.raises(expected) as caught:
        await CosmosRiskDocuments(container).create(  # type: ignore[arg-type]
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
        await CosmosRiskDocuments(container).replace(  # type: ignore[arg-type]
            {"id": "a", "customer_id": "acme", "domain_id": "d"}, if_match='"e1"'
        )
    assert caught.value.reason == DOCUMENT_MODIFIED


async def test_a_missing_document_reads_as_none() -> None:
    container = FakeContainer()
    container.fail = CosmosResourceNotFoundError()
    assert await CosmosRiskDocuments(container).read("acme", "d", "x") is None  # type: ignore[arg-type]
