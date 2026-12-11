"""Shared conformance checks for the ``ObjectStore`` port (PRP-88 item 2).

Each check takes a factory returning a FRESH, empty ``ObjectStore`` and raises ``AssertionError`` on
a violation. Adapters (Azure Blob on Azurite, S3, GCS) run the same table.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable

from neurosphere_core.errors import NotFoundError
from neurosphere_core.objectstore import ObjectStore

StoreFactory = Callable[[], ObjectStore]
Check = Callable[[StoreFactory], Awaitable[None]]


async def check_first_write_wins_under_concurrency(factory: StoreFactory) -> None:
    store = factory()
    payloads = [f"writer-{i}".encode() for i in range(8)]
    results = await asyncio.gather(*(store.put_if_absent("race/object", p) for p in payloads))
    assert results.count(True) == 1, f"exactly one writer must create the object: {results}"
    assert results.count(False) == 7
    winner = payloads[results.index(True)]
    assert await store.get("race/object") == winner, "stored bytes must be the winner's"


async def check_put_if_absent_keeps_existing(factory: StoreFactory) -> None:
    store = factory()
    assert await store.put_if_absent("k", b"one", metadata={"sha256": "aa"}) is True
    assert await store.put_if_absent("k", b"two", metadata={"sha256": "bb"}) is False
    assert await store.get("k") == b"one"
    info = await store.head("k")
    assert info is not None and info.metadata.get("sha256") == "aa"


async def check_put_overwrites(factory: StoreFactory) -> None:
    store = factory()
    await store.put("k", b"one")
    await store.put("k", b"second")
    assert await store.get("k") == b"second"
    info = await store.head("k")
    assert info is not None and info.size == len(b"second")


async def check_get_missing_raises_not_found(factory: StoreFactory) -> None:
    store = factory()
    try:
        await store.get("nope")
    except NotFoundError:
        return
    raise AssertionError("get of a missing name must raise NotFoundError")


async def check_head_missing_is_none(factory: StoreFactory) -> None:
    assert await factory().head("nope") is None


async def check_list_prefix_across_pages(factory: StoreFactory) -> None:
    store = factory()
    names = [f"bulk/{i:05d}" for i in range(1205)]
    for start in range(0, len(names), 100):
        await asyncio.gather(*(store.put(n, b"x") for n in names[start : start + 100]))
    await store.put("other/one", b"x")
    listed = [info.name async for info in store.list("bulk/")]
    assert listed == names, f"expected {len(names)} sorted names, got {len(listed)}"


async def check_metadata_round_trip(factory: StoreFactory) -> None:
    store = factory()
    meta = {"sha256": "ab12", "reason": "malformed", "customer_id": "cust-a"}
    await store.put("m/one", b"data", metadata=meta)
    head = await store.head("m/one")
    assert head is not None and dict(head.metadata) == meta
    listed = [i async for i in store.list("m/", include_metadata=True)]
    assert [(i.name, i.size, dict(i.metadata)) for i in listed] == [("m/one", 4, meta)]
    bare = [i async for i in store.list("m/", include_metadata=False)]
    assert [i.name for i in bare] == ["m/one"]


async def check_delete_is_idempotent(factory: StoreFactory) -> None:
    store = factory()
    await store.delete("never-there")
    await store.put("k", b"x")
    await store.delete("k")
    await store.delete("k")
    assert await store.head("k") is None
    assert [i async for i in store.list("k")] == []


async def check_customer_prefix_isolation(factory: StoreFactory) -> None:
    store = factory()
    await store.put("cust-a/1", b"a")
    await store.put("cust-a/2", b"a")
    await store.put("cust-b/1", b"b")
    await store.put("cust-ab/1", b"c")
    assert [i.name async for i in store.list("cust-a/")] == ["cust-a/1", "cust-a/2"]
    assert [i.name async for i in store.list("cust-b/")] == ["cust-b/1"]


CHECKS: dict[str, Check] = {
    "first_write_wins_under_concurrency": check_first_write_wins_under_concurrency,
    "put_if_absent_keeps_existing": check_put_if_absent_keeps_existing,
    "put_overwrites": check_put_overwrites,
    "get_missing_raises_not_found": check_get_missing_raises_not_found,
    "head_missing_is_none": check_head_missing_is_none,
    "list_prefix_across_pages": check_list_prefix_across_pages,
    "metadata_round_trip": check_metadata_round_trip,
    "delete_is_idempotent": check_delete_is_idempotent,
    "customer_prefix_isolation": check_customer_prefix_isolation,
}
