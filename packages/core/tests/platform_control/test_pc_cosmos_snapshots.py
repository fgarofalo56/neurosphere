"""``CosmosPriorStateStore``: create-only snapshots with per-item TTL (PRP-108 item 3).

Unit tests run on a fake container client; the ``integration`` test runs on the compose emulator
(127.0.0.1:8081) and is deselected by the python CI job.
"""

from __future__ import annotations

import base64
import uuid
from collections.abc import AsyncIterator
from typing import Any

import pytest
import pytest_asyncio
from azure.cosmos.exceptions import (
    CosmosHttpResponseError,
    CosmosResourceExistsError,
    CosmosResourceNotFoundError,
)
from neurosphere_core.actions.platform_control import (
    DEFAULT_SNAPSHOT_CONTAINER,
    DEFAULT_SNAPSHOT_TTL_SECONDS,
    PRIOR_STATE_CONFLICT,
    CosmosPriorStateStore,
    PriorStateStore,
    create_snapshot_container,
    snapshot_key,
)
from neurosphere_core.errors import (
    DependencyTransientError,
    InvalidSchemaError,
    RateLimitedError,
    StaleVersionError,
)
from neurosphere_core.stores.containers import TTL_PER_ITEM, container_spec

CUSTOMER = "acme"
KEY = snapshot_key("capture_policy_change", "intent-test-0001")
PAYLOAD: dict[str, Any] = {
    "target_id": "commercial:acme:neurosphere:capture_policy:support-capture",
    "prior": {"state": "proposed", "version": 1},
}


class FakeContainer:
    """``create_item``/``read_item`` over a dict keyed by (partition, id); knobs inject faults."""

    def __init__(self) -> None:
        self.rows: dict[tuple[str, str], dict[str, Any]] = {}
        self.create_error: Exception | None = None
        self.read_error: Exception | None = None
        self.creates = 0

    async def create_item(self, body: dict[str, Any]) -> dict[str, Any]:
        self.creates += 1
        if self.create_error is not None:
            raise self.create_error
        slot = (body["customer_id"], body["id"])
        if slot in self.rows:
            raise CosmosResourceExistsError(status_code=409, message="Conflict")
        self.rows[slot] = dict(body)
        return dict(body)

    async def read_item(self, item: str, partition_key: str) -> dict[str, Any]:
        if self.read_error is not None:
            raise self.read_error
        row = self.rows.get((partition_key, item))
        if row is None:
            raise CosmosResourceNotFoundError(status_code=404, message="NotFound")
        return {**row, "_etag": "etag-1", "_ts": 1}


def make_store(container: FakeContainer | None = None) -> tuple[CosmosPriorStateStore, Any]:
    fake = container or FakeContainer()
    return CosmosPriorStateStore(fake), fake  # type: ignore[arg-type]


def test_constants_match_the_registry() -> None:
    spec = container_spec(DEFAULT_SNAPSHOT_CONTAINER)
    assert spec.partition_key_paths == ("/customer_id",)
    assert spec.default_ttl == TTL_PER_ITEM
    assert DEFAULT_SNAPSHOT_TTL_SECONDS == 90 * 24 * 3600


def test_satisfies_the_port() -> None:
    store, _ = make_store()
    assert isinstance(store, PriorStateStore)


def test_ttl_must_be_positive() -> None:
    with pytest.raises(ValueError):
        CosmosPriorStateStore(FakeContainer(), ttl_seconds=0)  # type: ignore[arg-type]


async def test_put_creates_one_document_with_id_partition_and_ttl() -> None:
    store, fake = make_store()
    await store.put(CUSTOMER, KEY, PAYLOAD)
    row = fake.rows[(CUSTOMER, KEY)]
    assert row["id"] == KEY
    assert row["customer_id"] == CUSTOMER
    assert row["ttl"] == DEFAULT_SNAPSHOT_TTL_SECONDS
    assert set(row) == {"id", "customer_id", "payload", "ttl"}
    assert await store.get(CUSTOMER, KEY) == PAYLOAD


async def test_identical_put_is_idempotent() -> None:
    store, fake = make_store()
    await store.put(CUSTOMER, KEY, PAYLOAD)
    await store.put(CUSTOMER, KEY, dict(reversed(list(PAYLOAD.items()))))
    assert fake.creates == 2
    assert len(fake.rows) == 1


async def test_different_put_is_prior_state_conflict_and_never_replaces() -> None:
    store, _ = make_store()
    await store.put(CUSTOMER, KEY, PAYLOAD)
    with pytest.raises(StaleVersionError) as caught:
        await store.put(CUSTOMER, KEY, {**PAYLOAD, "prior": {"state": "active", "version": 2}})
    assert caught.value.reason == PRIOR_STATE_CONFLICT
    assert await store.get(CUSTOMER, KEY) == PAYLOAD


async def test_absent_is_none_and_partitions_are_isolated() -> None:
    store, _ = make_store()
    assert await store.get(CUSTOMER, KEY) is None
    await store.put(CUSTOMER, KEY, PAYLOAD)
    assert await store.get("other-customer", KEY) is None


async def test_conflict_with_an_expired_document_is_transient() -> None:
    fake = FakeContainer()
    fake.create_error = CosmosResourceExistsError(status_code=409, message="Conflict")
    store, _ = make_store(fake)
    with pytest.raises(DependencyTransientError) as caught:
        await store.put(CUSTOMER, KEY, PAYLOAD)
    assert caught.value.reason == "prior_state_store_unavailable"


@pytest.mark.parametrize("key", ["", "a/b", "x" * 256, "q?"])
async def test_bad_keys_are_refused_before_any_call(key: str) -> None:
    store, fake = make_store()
    with pytest.raises(InvalidSchemaError):
        await store.put(CUSTOMER, key, PAYLOAD)
    with pytest.raises(InvalidSchemaError):
        await store.get(CUSTOMER, key)
    assert fake.creates == 0


async def test_throttle_and_outage_are_mapped_without_sdk_text() -> None:
    fake = FakeContainer()
    fake.create_error = CosmosHttpResponseError(status_code=429, message="sdk detail text")
    store, _ = make_store(fake)
    with pytest.raises(RateLimitedError):
        await store.put(CUSTOMER, KEY, PAYLOAD)
    fake.create_error = None
    fake.read_error = CosmosHttpResponseError(status_code=503, message="sdk detail text")
    with pytest.raises(DependencyTransientError) as caught:
        await store.get(CUSTOMER, KEY)
    assert caught.value.reason == "prior_state_store_unavailable"
    assert "sdk detail text" not in str(caught.value)


async def test_tampered_document_is_invalid() -> None:
    store, fake = make_store()
    await store.put(CUSTOMER, KEY, PAYLOAD)
    fake.rows[(CUSTOMER, KEY)]["payload"] = "not json"
    with pytest.raises(DependencyTransientError) as caught:
        await store.get(CUSTOMER, KEY)
    assert caught.value.reason == "prior_state_record_invalid"
    fake.rows[(CUSTOMER, KEY)]["payload"] = {"inline": "object"}
    with pytest.raises(DependencyTransientError):
        await store.get(CUSTOMER, KEY)


# -- emulator ---------------------------------------------------------------------------------


@pytest_asyncio.fixture
async def emulator_store(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[CosmosPriorStateStore]:
    from neurosphere_core.clients import ClientLifetime, create_cosmos_client
    from neurosphere_core.cloud import Settings

    monkeypatch.setenv("NS_ENV", "local")
    monkeypatch.setenv("NS_COSMOS_ENDPOINT", "http://127.0.0.1:8081")
    monkeypatch.setenv("NS_COSMOS_KEY", base64.b64encode(b"emulator-ignores-this").decode())
    async with ClientLifetime() as lifetime:
        client = create_cosmos_client(Settings(env="local"), lifetime=lifetime)
        db = await client.create_database_if_not_exists(f"ns_pcsnap_{uuid.uuid4().hex[:12]}")
        try:
            container = await create_snapshot_container(db)
            yield CosmosPriorStateStore(container)
        finally:
            await client.delete_database(db.id)


@pytest.mark.integration
async def test_emulator_create_compare_and_read(emulator_store: CosmosPriorStateStore) -> None:
    await emulator_store.put(CUSTOMER, KEY, PAYLOAD)
    await emulator_store.put(CUSTOMER, KEY, PAYLOAD)
    with pytest.raises(StaleVersionError) as caught:
        await emulator_store.put(CUSTOMER, KEY, {**PAYLOAD, "prior": None})
    assert caught.value.reason == PRIOR_STATE_CONFLICT
    assert await emulator_store.get(CUSTOMER, KEY) == PAYLOAD
    assert await emulator_store.get("other-customer", KEY) is None
