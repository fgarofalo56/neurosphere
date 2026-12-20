"""The Cosmos incident documents on a fake container: partitions, SQL shape, error mapping."""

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
from neurosphere_core.incidents.cosmos_store import (
    CosmosIncidentDocuments,
    incident_stores_on_database,
)
from neurosphere_core.incidents.models import DOCUMENT_EXISTS, DOCUMENT_MODIFIED
from neurosphere_core.incidents.store import DocQuery
from neurosphere_core.stores.containers import container_spec

DOMAIN = "commercial:acme:catalog:domain:a"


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


def test_the_stores_use_the_containers_prp127_declared() -> None:
    database = FakeDatabase()
    incident_stores_on_database(database)
    assert database.names == ["alert_rules", "incidents"]
    for name in database.names:
        assert container_spec(name).partition_key_paths == ("/customer_id", "/domain_id")


async def test_partition_queries_stay_in_one_partition() -> None:
    container = FakeContainer()
    docs = CosmosIncidentDocuments(container)  # type: ignore[arg-type]
    assert await docs.read("acme", DOMAIN, "inc") == ({"id": "inc"}, '"e1"')
    rows = await docs.query(
        "acme",
        DOMAIN,
        DocQuery(
            "incident",
            equals={"severity": "high"},
            one_of=("status", ("open", "acknowledged")),
            contains=("affected_entity_ids", "commercial:acme:foundry:agent:x"),
            order_by="opened_at",
            descending=True,
        ),
    )
    assert rows == [({"id": "a"}, '"e4"')]
    sql, kwargs = next(c[1] for c in container.calls if c[0] == "query")
    assert kwargs["partition_key"] == ["acme", DOMAIN]
    assert "c.status IN (@in0, @in1)" in sql
    assert "ARRAY_CONTAINS(c.affected_entity_ids, @member)" in sql
    assert sql.count("ORDER BY") == 1
    with pytest.raises(ValueError):
        await docs.query("acme", DOMAIN, DocQuery("x", order_by="bad field"))


async def test_the_customer_query_filters_by_customer() -> None:
    container = FakeContainer()
    docs = CosmosIncidentDocuments(container)  # type: ignore[arg-type]
    await docs.query_customer("acme", DocQuery("alert_rule"))
    sql, kwargs = next(c[1] for c in container.calls if c[0] == "query")
    assert "c.customer_id = @customer" in sql
    assert {"name": "@customer", "value": "acme"} in kwargs["parameters"]
    assert "partition_key" not in kwargs


@pytest.mark.parametrize(
    ("error", "expected", "reason"),
    [
        (CosmosResourceExistsError(), StaleVersionError, DOCUMENT_EXISTS),
        (CosmosHttpResponseError(status_code=429), RateLimitedError, None),
        (
            CosmosHttpResponseError(status_code=503),
            DependencyTransientError,
            "incident_store_unavailable",
        ),
    ],
)
async def test_create_errors_are_mapped(
    error: Exception, expected: type, reason: str | None
) -> None:
    container = FakeContainer()
    container.fail = error
    with pytest.raises(expected) as caught:
        await CosmosIncidentDocuments(container).create(  # type: ignore[arg-type]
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
        await CosmosIncidentDocuments(container).replace(  # type: ignore[arg-type]
            {"id": "a", "customer_id": "acme", "domain_id": "d"}, if_match='"e1"'
        )
    assert caught.value.reason == DOCUMENT_MODIFIED


async def test_a_missing_document_reads_as_none() -> None:
    container = FakeContainer()
    container.fail = CosmosResourceNotFoundError()
    assert await CosmosIncidentDocuments(container).read("acme", "d", "x") is None  # type: ignore[arg-type]
