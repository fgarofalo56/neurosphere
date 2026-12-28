"""Checks every interaction ``IndexBackend`` must pass, then the PRP-102/83 purge and legal-hold
path over it. ``world`` is the index. Content lives in a blob twin, never in the index."""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from dp_support import CORE_TESTS, load
from neurosphere_core.interactions.blob_content import (
    InMemoryInteractionContent,
    content_blob_name,
)
from neurosphere_core.interactions.lifecycle_delete import (
    InteractionLifecycleBackend,
    interaction_record_id,
)
from neurosphere_core.interactions.models import InteractionQuery, InteractionStoreError

support: Any = load("dp_interaction_support", CORE_TESTS / "interaction_store" / "_support.py")


def _customer() -> str:
    return f"c{uuid.uuid4().hex[:12]}"


def _domain(customer: str, name: str = "support") -> str:
    return f"commercial:{customer}:neurosphere:domain:{name}"


def record(customer: str, **overrides: Any) -> Any:
    values: dict[str, Any] = {
        "customer_id": customer,
        "domain_id": _domain(customer),
        "agent_id": f"commercial:{customer}:neurosphere:agent:bot",
    }
    values.update(overrides)
    return support.make_record(values.pop("interaction_id", str(uuid.uuid4())), **values)


def query(customer: str, **overrides: Any) -> InteractionQuery:
    values: dict[str, Any] = {"customer_id": customer, "domain_id": _domain(customer)}
    values.update(overrides)
    return InteractionQuery(**values)


def ids(records: Any) -> list[str]:
    return [r.interaction_id.root for r in records]


async def check_create_get_replace_delete(world: Any) -> None:
    customer = _customer()
    one = record(customer)
    domain, key = _domain(customer), one.interaction_id.root
    assert await world.get(customer, domain, key) is None
    with pytest.raises(InteractionStoreError) as missing:
        await world.replace(one)
    assert missing.value.reason == "interaction_not_found"
    await world.create(one)
    with pytest.raises(InteractionStoreError) as exists:
        await world.create(one)
    assert exists.value.reason == "interaction_exists"
    assert await world.get(customer, domain, key) == one
    changed = record(customer, interaction_id=key, sensitivity_categories=[])
    await world.replace(changed)
    assert await world.get(customer, domain, key) == changed
    done1 = await world.delete(customer, domain, key)
    assert done1 is True
    done2 = await world.delete(customer, domain, key)
    assert done2 is False


async def check_concurrent_creates_have_one_winner(world: Any) -> None:
    one = record(_customer())
    results = await asyncio.gather(*(world.create(one) for _ in range(6)), return_exceptions=True)
    assert results.count(None) == 1
    assert all(r is None or getattr(r, "reason", "") == "interaction_exists" for r in results)


async def check_paging_is_newest_first_without_gaps(world: Any) -> None:
    customer = _customer()
    made = []
    for n in range(11):  # several records share a captured_at: the id breaks the tie
        item = record(customer, captured_at=f"2026-11-20T10:15:0{n % 3}.000000Z")
        await world.create(item)
        made.append(item)
    expected = [
        r.interaction_id.root
        for r in sorted(
            made, key=lambda r: (r.captured_at.root, r.interaction_id.root), reverse=True
        )
    ]
    seen: list[str] = []
    token = None
    for _ in range(10):
        page = await world.query(query(customer, page_size=4, continuation=token))
        seen += ids(page.items)
        token = page.continuation
        if token is None:
            break
    assert seen == expected
    first = await world.query(query(customer, page_size=4))
    with pytest.raises(InteractionStoreError) as foreign:
        token = first.continuation
        await world.query(query(customer, page_size=4, tool_id="x", continuation=token))
    assert foreign.value.reason == "invalid_query"


async def check_filters(world: Any) -> None:
    customer = _customer()
    plain = record(customer, sensitivity_categories=[], findings_summary=[])
    rich = record(
        customer,
        tool_id=f"commercial:{customer}:neurosphere:tool:t",
        data_asset_ids=[f"commercial:{customer}:neurosphere:data_asset:d"],
        captured_at="2026-11-21T00:00:00.000000Z",
    )
    await world.create(plain)
    await world.create(rich)
    only_rich = ids([rich])
    tool = f"commercial:{customer}:neurosphere:tool:t"
    asset = f"commercial:{customer}:neurosphere:data_asset:d"
    for filters in (
        {"tool_id": tool},
        {"data_asset_id": asset},
        {"sensitivity_category": "pii"},
        {"detected_category": "email_address"},
        {"captured_from": datetime(2026, 11, 21, tzinfo=UTC)},
    ):
        assert ids((await world.query(query(customer, **filters))).items) == only_rich, filters
    before = await world.query(query(customer, captured_before=datetime(2026, 11, 21, tzinfo=UTC)))
    assert ids(before.items) == ids([plain])


async def check_customers_and_domains_never_cross(world: Any) -> None:
    one, two = _customer(), _customer()
    mine = record(one)
    theirs = record(two, interaction_id=mine.interaction_id.root)
    other_domain = record(one, domain_id=_domain(one, "sales"))
    for item in (mine, theirs, other_domain):
        await world.create(item)
    key = mine.interaction_id.root
    assert ids((await world.query(query(one))).items) == [key]
    assert await world.get(two, _domain(one), key) is None
    assert sorted(ids(await world.list_records(limit=10, customer_id=one))) == sorted(
        [key, other_domain.interaction_id.root]
    )
    done3 = await world.delete(two, _domain(two), key)
    assert done3 is True
    assert await world.get(one, _domain(one), key) == mine
    every = ids(await world.list_records(limit=100, customer_id=one))
    after = ids(await world.list_records(limit=100, customer_id=one, after=every[0]))
    assert after == every[1:]


async def check_subject_purge_removes_index_and_blob(world: Any) -> None:
    """PRP-102 item 5 and PRP-83: blob first, then index; pseudonymize clears the person and the
    content pointer; export carries metadata only."""
    customer = _customer()
    person = f"commercial:{customer}:entra:person:p-" + "a" * 64
    content = InMemoryInteractionContent()
    one, two = (record(customer, principal_id=person) for _ in range(2))
    for item in (one, two):
        await world.create(item)
    backend = InteractionLifecycleBackend(world, content, customer_id=customer)
    found = await backend.page_by_subject(person, 10, None)
    keys = [interaction_record_id(r.interaction_id.root, _domain(customer)) for r in (one, two)]
    assert sorted(doc["id"] for doc in found) == sorted(keys)
    first = await backend.read(keys[0])
    assert first is not None and first["data_class"] == "interaction_content"
    assert "content_ref" not in await backend.project(keys[0])
    blobs = [
        content_blob_name(
            customer,
            _domain(customer),
            datetime.fromisoformat(r.captured_at.root),
            r.interaction_id.root,
        )
        for r in (one, two)
    ]
    for name in blobs:
        await content.put(name, b"sealed-envelope")
    await backend.redact_subject(keys[0])
    redacted = await world.get(customer, _domain(customer), one.interaction_id.root)
    assert redacted is not None
    assert redacted.principal_id is None and redacted.content_ref is None
    await backend.remove(keys[1])
    await backend.remove(keys[1])
    assert await backend.read(keys[1]) is None
    assert await backend.page_by_subject(person, 10, None) == []
    assert content.blobs == {}  # both the pseudonymized and the purged body are gone
    stranger = InteractionLifecycleBackend(world, content, customer_id=_customer())
    assert await stranger.read(keys[0]) is None
    await stranger.remove(keys[0])
    assert await backend.read(keys[0]) is not None


CHECKS = {
    name.removeprefix("check_"): check
    for name, check in list(globals().items())
    if name.startswith("check_")
}
