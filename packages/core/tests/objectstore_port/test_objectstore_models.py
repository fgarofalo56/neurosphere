"""PRP-88 item 2: object-store port models and in-memory validation."""

from __future__ import annotations

import dataclasses

import pytest
from neurosphere_core.objectstore import InMemoryObjectStore, ObjectInfo, ObjectStore


def test_object_info_is_frozen() -> None:
    info = ObjectInfo(name="a", size=1, metadata={})
    with pytest.raises(dataclasses.FrozenInstanceError):
        info.size = 2  # type: ignore[misc]


def test_in_memory_store_satisfies_the_protocol() -> None:
    assert isinstance(InMemoryObjectStore(), ObjectStore)


@pytest.mark.parametrize(
    "metadata",
    [{"Reason": "x"}, {"reason": "café"}, {"naïve": "x"}, {"": "x"}],
)
async def test_invalid_metadata_raises_value_error(metadata: dict[str, str]) -> None:
    store = InMemoryObjectStore()
    with pytest.raises(ValueError, match="metadata"):
        await store.put("k", b"x", metadata=metadata)
    with pytest.raises(ValueError, match="metadata"):
        await store.put_if_absent("k", b"x", metadata=metadata)
    assert await store.head("k") is None


async def test_empty_name_rejected() -> None:
    with pytest.raises(ValueError, match="name"):
        await InMemoryObjectStore().put("", b"x")


async def test_stored_metadata_is_a_copy_and_read_only() -> None:
    store = InMemoryObjectStore()
    meta = {"a": "1"}
    await store.put("k", b"x", metadata=meta)
    meta["a"] = "changed"
    info = await store.head("k")
    assert info is not None
    assert info.metadata["a"] == "1"
    with pytest.raises(TypeError):
        info.metadata["a"] = "2"  # type: ignore[index]


async def test_list_omits_metadata_when_not_requested() -> None:
    store = InMemoryObjectStore()
    await store.put("k", b"x", metadata={"a": "1"})
    infos = [i async for i in store.list("", include_metadata=False)]
    assert [(i.name, dict(i.metadata)) for i in infos] == [("k", {})]
