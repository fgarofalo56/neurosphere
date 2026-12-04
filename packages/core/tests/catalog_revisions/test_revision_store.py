"""RevisionStore contract (in-memory) and the record checks (PRP-76 item 1)."""

from __future__ import annotations

import pytest
from neurosphere_contracts.catalog.v1.entity_revision import EntityRevision
from neurosphere_core.catalog.revisions import (
    MAX_REVISION_PAGE_SIZE,
    InMemoryRevisionStore,
    RevisionStore,
    body_digest,
    build_revision,
    check_revision,
)
from neurosphere_core.catalog.revisions.record import plain
from neurosphere_core.errors import ForbiddenError, InvalidSchemaError

from .revisions_testkit import ACTOR, AGENT_ID, FINANCE, RETAIL, agent, make_scope, revision


def _versions(count: int) -> list[EntityRevision]:
    out: list[EntityRevision] = []
    previous = None
    for number in range(1, count + 1):
        out.append(revision(number, previous=previous, tags=[f"t{number}"]))
        previous = agent(number, tags=[f"t{number}"])
    return out


async def _filled(count: int) -> InMemoryRevisionStore:
    store = InMemoryRevisionStore()
    scope = make_scope([FINANCE])
    for item in _versions(count):
        stored = await store.append(scope, item)
        assert stored[1] is True
    return store


def test_store_satisfies_the_protocol() -> None:
    assert isinstance(InMemoryRevisionStore(), RevisionStore)


async def test_append_is_idempotent_and_never_overwrites() -> None:
    store = InMemoryRevisionStore()
    scope = make_scope([FINANCE])
    first = revision(1)
    changed = revision(1, display_name="Renamed")
    stored, created = await store.append(scope, first)
    assert created is True
    assert stored == first
    again, created_again = await store.append(scope, changed)
    assert created_again is False
    assert again == first  # the original, not the replay
    page = await store.list(scope, AGENT_ID)
    assert len(page.items) == 1
    assert (await store.get(scope, AGENT_ID, 1)) == first


async def test_list_is_newest_first_bounded_and_paged() -> None:
    store = await _filled(5)
    scope = make_scope([FINANCE])
    page = await store.list(scope, AGENT_ID, limit=2)
    assert [plain(r.entity_version) for r in page.items] == [5, 4]
    assert page.next_cursor == "4"
    second = await store.list(scope, AGENT_ID, limit=2, cursor=page.next_cursor)
    assert [plain(r.entity_version) for r in second.items] == [3, 2]
    last = await store.list(scope, AGENT_ID, limit=2, cursor=second.next_cursor)
    assert [plain(r.entity_version) for r in last.items] == [1]
    assert last.next_cursor is None


async def test_exact_fit_page_has_no_cursor() -> None:
    store = await _filled(3)
    page = await store.list(make_scope([FINANCE]), AGENT_ID, limit=3)
    assert len(page.items) == 3
    assert page.next_cursor is None


async def test_limit_is_clamped() -> None:
    store = await _filled(3)
    scope = make_scope([FINANCE])
    assert len((await store.list(scope, AGENT_ID, limit=0)).items) == 1
    assert len((await store.list(scope, AGENT_ID, limit=10_000)).items) == 3
    assert MAX_REVISION_PAGE_SIZE <= 100


@pytest.mark.parametrize("cursor", ["abc", "0", "-3", "1.5", "", " 2"])
async def test_a_malformed_cursor_is_refused(cursor: str) -> None:
    store = await _filled(2)
    with pytest.raises(InvalidSchemaError) as caught:
        await store.list(make_scope([FINANCE]), AGENT_ID, cursor=cursor)
    assert caught.value.reason == "invalid_cursor"


async def test_other_customer_and_cloud_see_nothing() -> None:
    store = await _filled(2)
    for scope in (
        make_scope([FINANCE], customer="fabrikam"),
        make_scope([FINANCE], cloud="government"),
    ):
        assert (await store.list(scope, AGENT_ID)).items == ()
        assert await store.get(scope, AGENT_ID, 1) is None


async def test_unreachable_domain_sees_nothing_and_empty_scope_too() -> None:
    store = await _filled(2)
    for scope in (make_scope([RETAIL]), make_scope([])):
        assert (await store.list(scope, AGENT_ID)).items == ()
        assert await store.get(scope, AGENT_ID, 2) is None


async def test_append_outside_scope_is_forbidden() -> None:
    store = InMemoryRevisionStore()
    with pytest.raises(ForbiddenError):
        await store.append(make_scope([RETAIL]), revision(1))
    with pytest.raises(ForbiddenError):
        await store.append(make_scope([FINANCE], customer="fabrikam"), revision(1))


async def test_append_refuses_an_incoherent_record() -> None:
    store = InMemoryRevisionStore()
    broken = revision(1).model_copy(update={"revision_id": f"{AGENT_ID}@9"})
    with pytest.raises(InvalidSchemaError):
        await store.append(make_scope([FINANCE]), broken)


async def test_returned_records_are_copies() -> None:
    store = await _filled(1)
    scope = make_scope([FINANCE])
    got = await store.get(scope, AGENT_ID, 1)
    assert got is not None
    got.changed_fields.clear()
    again = await store.get(scope, AGENT_ID, 1)
    assert again is not None
    assert again.changed_fields


def test_builder_fills_header_digest_and_changed_fields() -> None:
    first = revision(1)
    assert first.revision_id == f"{AGENT_ID}@1"
    assert first.previous_version is None
    assert first.body_sha256 == body_digest(first.body)
    assert first.body_sha256.startswith("sha256:")
    second = build_revision(
        agent(2, display_name="Renamed", tags=["x"]),
        operation="update",
        previous=agent(1),
        recorded_by=ACTOR,
        recorded_at="2026-11-30T11:00:00Z",
        change_reason="rename",
    )
    assert [plain(f) for f in second.changed_fields] == ["display_name", "tags"]
    assert plain(second.previous_version) == 1
    assert plain(second.entity_version) == 2
    assert plain(second.change_reason) == "rename"


def test_server_owned_fields_never_count_as_changes() -> None:
    second = revision(2, previous=agent(1))
    assert second.changed_fields == []


def test_digest_is_stable_and_sensitive() -> None:
    assert revision(1).body_sha256 == revision(1).body_sha256
    assert revision(1).body_sha256 != revision(1, display_name="Other").body_sha256


def test_check_rejects_a_mismatched_id_version_and_body() -> None:
    good = revision(1)
    check_revision(good)
    bad_digest = good.model_copy(update={"body_sha256": "sha256:" + "0" * 64})
    with pytest.raises(InvalidSchemaError):
        check_revision(bad_digest)
    bad_id = good.model_copy(update={"revision_id": f"{AGENT_ID}@2"})
    with pytest.raises(InvalidSchemaError):
        check_revision(bad_id)
    other = revision(2, previous=agent(1))
    bad_header = good.model_copy(update={"body": other.body})
    with pytest.raises(InvalidSchemaError):
        check_revision(bad_header)


def test_check_rejects_a_previous_version_that_is_not_lower() -> None:
    good = revision(2, previous=agent(1))
    bad = good.model_copy(update={"previous_version": good.entity_version})
    with pytest.raises(InvalidSchemaError):
        check_revision(bad)


def test_check_revalidates_the_body_against_its_entity_model() -> None:
    good = revision(1)
    tampered_body = good.body.model_copy(update={"display_name": ""})
    tampered = good.model_copy(
        update={"body": tampered_body, "body_sha256": body_digest(tampered_body)}
    )
    with pytest.raises(InvalidSchemaError):
        check_revision(tampered)
