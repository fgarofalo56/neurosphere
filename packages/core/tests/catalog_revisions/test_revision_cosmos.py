"""CosmosRevisionStore over the in-process fake container (emulator run: integration suites)."""

from __future__ import annotations

import pytest
from azure.cosmos.exceptions import CosmosHttpResponseError
from hitl_cosmos.fake_container import (  # pyright: ignore[reportMissingImports]
    FakeContainer,
    throttled,
)
from neurosphere_core.catalog.revisions import CosmosRevisionStore, RevisionStore
from neurosphere_core.catalog.revisions.cosmos import (
    DEFAULT_REVISIONS_CONTAINER,
    REVISIONS_PARTITION_KEY_PATHS,
)
from neurosphere_core.catalog.revisions.record import plain
from neurosphere_core.errors import DependencyTransientError, ForbiddenError, RateLimitedError
from neurosphere_core.stores import containers

from .revisions_testkit import AGENT_ID, FINANCE, RETAIL, agent, make_scope, revision


def make_store() -> tuple[CosmosRevisionStore, FakeContainer]:
    container = FakeContainer(REVISIONS_PARTITION_KEY_PATHS)
    return CosmosRevisionStore(container), container  # type: ignore[arg-type]


def test_satisfies_the_protocol_and_matches_the_registry() -> None:
    store, _ = make_store()
    assert isinstance(store, RevisionStore)
    spec = containers.container_spec(DEFAULT_REVISIONS_CONTAINER)
    assert DEFAULT_REVISIONS_CONTAINER == "catalog_revisions"
    assert (
        spec.partition_key_paths == REVISIONS_PARTITION_KEY_PATHS == ("/customer_id", "/domain_id")
    )


async def test_documents_are_partitioned_and_append_only() -> None:
    store, container = make_store()
    scope = make_scope([FINANCE])
    stored, created = await store.append(scope, revision(1))
    assert created is True
    assert stored.revision_id == f"{AGENT_ID}@1"
    ((partition, doc_id),) = container.docs
    assert partition == ("contoso", FINANCE)
    assert doc_id == f"{AGENT_ID}@1"
    assert container.calls == ["create_item"]


async def test_replay_returns_the_stored_revision_and_does_not_overwrite() -> None:
    store, container = make_store()
    scope = make_scope([FINANCE])
    first = revision(1)
    await store.append(scope, first)
    replay, created = await store.append(scope, revision(1, display_name="Renamed"))
    assert created is False
    assert replay == first
    assert "replace_item" not in container.calls
    assert "upsert_item" not in container.calls
    assert "delete_item" not in container.calls
    assert len(container.docs) == 1


async def test_ids_with_a_slash_are_stored_under_a_legal_cosmos_id() -> None:
    store, container = make_store()
    scope = make_scope([FINANCE])
    slashed = f"{AGENT_ID}/blue"
    await store.append(scope, revision(1, id=slashed))
    ((_, doc_id),) = container.docs
    assert "/" not in doc_id
    got = await store.get(scope, slashed, 1)
    assert got is not None
    assert plain(got.entity_id) == slashed


async def test_list_newest_first_with_cursor() -> None:
    store, _ = make_store()
    scope = make_scope([FINANCE])
    previous = None
    for number in range(1, 6):
        await store.append(scope, revision(number, previous=previous))
        previous = agent(number)
    page = await store.list(scope, AGENT_ID, limit=2)
    assert [plain(r.entity_version) for r in page.items] == [5, 4]
    assert page.next_cursor == "4"
    rest = await store.list(scope, AGENT_ID, limit=10, cursor=page.next_cursor)
    assert [plain(r.entity_version) for r in rest.items] == [3, 2, 1]
    assert rest.next_cursor is None


async def test_reads_are_bounded_by_cloud_customer_and_domains() -> None:
    store, container = make_store()
    await store.append(make_scope([FINANCE]), revision(1))
    await store.list(make_scope([FINANCE, RETAIL]), AGENT_ID)
    sql, params, partition = container.queries[-1]
    assert partition is None
    assert "c.cloud = @cloud" in sql
    assert "c.customer_id = @customer" in sql
    assert "ARRAY_CONTAINS(@domains, c.domain_id)" in sql
    assert params["@domains"] == [FINANCE, RETAIL]


async def test_scope_isolation() -> None:
    store, _ = make_store()
    await store.append(make_scope([FINANCE]), revision(1))
    for scope in (
        make_scope([FINANCE], customer="fabrikam"),
        make_scope([FINANCE], cloud="government"),
        make_scope([RETAIL]),
        make_scope([]),
        make_scope([RETAIL, "commercial:contoso:neurosphere:domain:ops"]),
    ):
        assert (await store.list(scope, AGENT_ID)).items == ()
        assert await store.get(scope, AGENT_ID, 1) is None
    assert await store.get(make_scope([RETAIL, FINANCE]), AGENT_ID, 1) is not None
    with pytest.raises(ForbiddenError):
        await store.append(make_scope([RETAIL]), revision(1))


async def test_backend_failure_is_a_transient_dependency_error() -> None:
    store, container = make_store()
    scope = make_scope([FINANCE])
    container.fail = CosmosHttpResponseError(status_code=503, message="down")
    for call in (
        store.append(scope, revision(1)),
        store.list(scope, AGENT_ID),
        store.get(scope, AGENT_ID, 1),
    ):
        with pytest.raises(DependencyTransientError) as caught:
            await call
        assert caught.value.reason == "catalog_revisions_unavailable"


async def test_throttling_is_rate_limited() -> None:
    store, container = make_store()
    container.fail = throttled()
    with pytest.raises(RateLimitedError):
        await store.list(make_scope([FINANCE]), AGENT_ID)


async def test_a_corrupt_stored_row_is_an_upstream_invalid_error() -> None:
    store, container = make_store()
    scope = make_scope([FINANCE])
    await store.append(scope, revision(1))
    for doc in container.docs.values():
        doc["body_sha256"] = "sha256:" + "0" * 64
    with pytest.raises(DependencyTransientError) as caught:
        await store.get(scope, AGENT_ID, 1)
    assert caught.value.reason == "catalog_revision_record_invalid"
