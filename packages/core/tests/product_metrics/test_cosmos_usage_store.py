"""Cosmos usage store on a fake container, and the container declaration (PRP-134 item 3)."""

from __future__ import annotations

import importlib
import json
from pathlib import Path
from typing import Any

import pytest
from azure.cosmos.exceptions import CosmosHttpResponseError, CosmosResourceExistsError
from neurosphere_core.errors import DependencyTransientError, RateLimitedError
from neurosphere_core.product_metrics.cosmos_store import (
    DEFAULT_USAGE_CONTAINER,
    PARTITION_KEY_PATHS,
    CosmosUsageStore,
    usage_store_on_database,
)
from neurosphere_core.product_metrics.digest import week_digest
from neurosphere_core.stores.containers import TTL_PER_ITEM, container_spec, export_document

ROOT = Path(__file__).resolve().parents[4]
CUSTOMER = "cust-cosmos"
TTL = 120 * 86_400


class FakeContainer:
    def __init__(self) -> None:
        self.docs: dict[tuple[str, str], dict[str, Any]] = {}
        self.queries: list[tuple[str, dict[str, Any]]] = []
        self.fail: Exception | None = None

    async def create_item(self, body: dict[str, Any]) -> dict[str, Any]:
        if self.fail:
            raise self.fail
        key = (body["customer_id"], body["id"])
        if key in self.docs:
            raise CosmosResourceExistsError()
        self.docs[key] = dict(body)
        return body

    def query_items(self, sql: str, **kwargs: Any) -> Any:
        self.queries.append((sql, kwargs))
        if self.fail:
            raise self.fail
        params = {p["name"]: p["value"] for p in kwargs["parameters"]}
        rows = [
            d
            for (customer, _), d in self.docs.items()
            if customer == kwargs["partition_key"]
            and d["doc_type"] == params["@doc_type"]
            and d["week"] == params["@week"]
        ]

        async def gen() -> Any:
            if "COUNT(1)" in sql:
                yield len(rows)
                return
            for row in rows[: params["@limit"]]:
                yield {"outcome": row["outcome"], "latency_ms": row["latency_ms"]}

        return gen()

    def get_container_client(self, name: str) -> FakeContainer:
        assert name == DEFAULT_USAGE_CONTAINER
        return self


async def test_active_user_is_create_only_and_counted_in_the_partition() -> None:
    fake = FakeContainer()
    store = CosmosUsageStore(fake)
    digest = week_digest(CUSTOMER, "2026-W50", "user-1")
    assert await store.record_active_user(CUSTOMER, "2026-W50", digest, ttl_seconds=TTL)
    assert not await store.record_active_user(CUSTOMER, "2026-W50", digest, ttl_seconds=TTL)
    assert await store.distinct_users(CUSTOMER, "2026-W50") == 1
    assert await store.distinct_users("other", "2026-W50") == 0
    assert fake.queries[-1][1]["partition_key"] == "other"
    (doc,) = fake.docs.values()
    assert doc["ttl"] == TTL and "user-1" not in json.dumps(doc)
    assert set(doc) == {"id", "customer_id", "doc_type", "week", "ttl"}


async def test_turn_documents_and_stats() -> None:
    store = CosmosUsageStore(FakeContainer())
    for i, (outcome, latency) in enumerate([("done", 100), ("done", 300), ("error", 200)]):
        assert await store.record_turn(
            CUSTOMER,
            "2026-W50",
            f"turn-{i}",
            outcome,  # type: ignore[arg-type]
            latency,
            ttl_seconds=TTL,
        )
    stats = await store.turn_stats(CUSTOMER, "2026-W50")
    assert stats.sample_count == 3 and stats.median_ms == 200
    assert stats.outcomes == {"done": 2, "error": 1} and not stats.truncated


async def test_outages_and_throttling_are_mapped_without_echoing_the_sdk() -> None:
    fake = FakeContainer()
    store = CosmosUsageStore(fake)
    fake.fail = RuntimeError("secret-looking-sdk-text")
    with pytest.raises(DependencyTransientError) as outage:
        await store.record_turn(CUSTOMER, "2026-W50", "t", "done", 1, ttl_seconds=TTL)
    assert outage.value.reason == "usage_store_unavailable"
    assert "secret-looking-sdk-text" not in str(outage.value)
    fake.fail = CosmosHttpResponseError(status_code=429, message="slow down")
    with pytest.raises(RateLimitedError):
        await store.distinct_users(CUSTOMER, "2026-W50")


def test_on_database_binds_the_declared_container() -> None:
    assert isinstance(usage_store_on_database(FakeContainer()), CosmosUsageStore)


def test_the_container_is_declared_where_the_registry_says() -> None:
    spec = container_spec("product_usage")
    assert spec.partition_key_paths == PARTITION_KEY_PATHS == ("/customer_id",)
    assert spec.default_ttl == TTL_PER_ITEM
    owner = importlib.import_module(spec.owner)
    assert owner.DEFAULT_USAGE_CONTAINER == DEFAULT_USAGE_CONTAINER == spec.name


def test_the_compose_export_and_the_bicep_input_declare_it() -> None:
    on_disk = json.loads((ROOT / "infra/compose/cosmos-containers.json").read_text("utf-8"))
    declared = {c["name"]: c for c in on_disk["containers"]}
    assert declared["product_usage"]["partition_key"]["paths"] == ["/customer_id"]
    assert declared["product_usage"]["default_ttl"] == -1
    assert on_disk == json.loads(json.dumps(export_document()))
    bicep = (ROOT / "infra/demo/modules/cosmos-data.bicep").read_text("utf-8")
    assert "loadJsonContent('../../compose/cosmos-containers.json')" in bicep
