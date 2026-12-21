"""The Cosmos safety store on a stateful fake container: partition, idempotency, error mapping."""

from __future__ import annotations

from typing import Any

import pytest
from azure.cosmos.exceptions import CosmosHttpResponseError, CosmosResourceExistsError
from neurosphere_core.errors import DependencyTransientError, RateLimitedError, StaleVersionError
from neurosphere_core.evaluation.safety import CONFLICT, idempotent_record_id, validate_record
from neurosphere_core.evaluation.safety.cosmos_store import (
    DEFAULT_SAFETY_CONTAINER,
    PARTITION_KEY_PATHS,
    CosmosSafetyEvaluationStore,
    safety_store_on_database,
)
from neurosphere_core.stores.containers import container_spec

from .safety_world import CUSTOMER, DOMAIN_A, VERSION_A, fresh_key, principal_id


class FakeContainer:
    def __init__(self) -> None:
        self.docs: dict[tuple[Any, ...], dict[str, Any]] = {}
        self.queries: list[tuple[str, dict[str, Any]]] = []
        self.fail: Exception | None = None

    async def create_item(self, body: dict[str, Any]) -> dict[str, Any]:
        if self.fail:
            raise self.fail
        key = (body["customer_id"], body["domain_id"], body["id"])
        if key in self.docs:
            raise CosmosResourceExistsError()
        self.docs[key] = {**body, "_etag": '"e1"', "_rid": "x"}
        return self.docs[key]

    async def read_item(self, item: str, partition_key: Any) -> dict[str, Any]:
        from azure.cosmos.exceptions import CosmosResourceNotFoundError

        found = self.docs.get((partition_key[0], partition_key[1], item))
        if found is None:
            raise CosmosResourceNotFoundError()
        return found

    def query_items(self, sql: str, **kwargs: Any) -> Any:
        self.queries.append((sql, kwargs))
        customer, domain = kwargs["partition_key"]
        subject = next(p["value"] for p in kwargs["parameters"] if p["name"] == "@subject")
        rows = [
            d
            for (c, dm, _), d in self.docs.items()
            if (c, dm) == (customer, domain) and d["subject_id"] == subject
        ]
        rows.sort(key=lambda d: d["performed_key"], reverse=True)

        async def gen() -> Any:
            for row in rows:
                yield row

        return gen()


def _record(**patch: Any) -> Any:
    body = {
        "schema_version": "1.0.0",
        "record_id": idempotent_record_id(
            CUSTOMER, DOMAIN_A, VERSION_A, principal_id("b"), fresh_key()
        ),
        "cloud": "commercial",
        "customer_id": CUSTOMER,
        "domain_id": DOMAIN_A,
        "subject_id": VERSION_A,
        "method": "benchmark",
        "origin": "imported",
        "tool_ref": None,
        "attack_categories": [],
        "performed_at": "2026-11-30T10:00:00Z",
        "performed_by": None,
        "findings_by_severity": {
            "critical": None,
            "high": None,
            "medium": None,
            "low": None,
            "info": None,
        },
        "passed": None,
        "evidence_refs": [],
        "imported_artifact_sha256": None,
        "dataset": None,
        "recorded_by": principal_id("b"),
        "recorded_at": "2026-12-01T12:00:00Z",
    }
    body.update(patch)
    return validate_record(body)


def test_the_store_uses_the_declared_container() -> None:
    names: list[str] = []

    class Database:
        def get_container_client(self, name: str) -> FakeContainer:
            names.append(name)
            return FakeContainer()

    safety_store_on_database(Database())
    assert names == [DEFAULT_SAFETY_CONTAINER] == ["safety_evaluation_records"]
    assert container_spec(DEFAULT_SAFETY_CONTAINER).partition_key_paths == PARTITION_KEY_PATHS


async def test_create_replay_and_conflict() -> None:
    container = FakeContainer()
    store = CosmosSafetyEvaluationStore(container)  # type: ignore[arg-type]
    record = _record()
    assert (await store.put(record, request_digest="d1")).created
    replay = await store.put(record, request_digest="d1")
    assert not replay.created and replay.stored.request_digest == "d1"
    with pytest.raises(StaleVersionError) as raised:
        await store.put(record, request_digest="d2")
    assert raised.value.reason == CONFLICT
    assert len(container.docs) == 1


async def test_reads_and_queries_stay_in_one_partition() -> None:
    container = FakeContainer()
    store = CosmosSafetyEvaluationStore(container)  # type: ignore[arg-type]
    older = _record(performed_at="2026-10-01T00:00:00Z")
    newer = _record(performed_at="2026-11-01T00:00:00Z")
    for record in (older, newer):
        await store.put(record, request_digest="d")
    rows = await store.list_for_subject(CUSTOMER, DOMAIN_A, VERSION_A, limit=10)
    assert [r.record.record_id.root for r in rows] == [newer.record_id.root, older.record_id.root]
    sql, kwargs = container.queries[0]
    assert kwargs["partition_key"] == [CUSTOMER, DOMAIN_A]
    assert sql.count("ORDER BY") == 1 and "@subject" in sql
    assert (
        await store.get(CUSTOMER, "commercial:acme:catalog:domain:b", newer.record_id.root) is None
    )


@pytest.mark.parametrize(
    ("error", "expected", "reason"),
    [
        (CosmosHttpResponseError(status_code=429), RateLimitedError, None),
        (
            CosmosHttpResponseError(status_code=503),
            DependencyTransientError,
            "safety_store_unavailable",
        ),
    ],
)
async def test_errors_are_mapped(error: Exception, expected: type, reason: str | None) -> None:
    container = FakeContainer()
    container.fail = error
    with pytest.raises(expected) as caught:
        await CosmosSafetyEvaluationStore(container).put(  # type: ignore[arg-type]
            _record(), request_digest="d"
        )
    if reason is not None:
        assert caught.value.reason == reason  # type: ignore[attr-defined]
