"""PRP-88 item 3: ``as_object_store`` passes ports through and wraps SDK-shaped containers."""

from __future__ import annotations

from typing import Any

import pytest
from neurosphere_core.objectstore import InMemoryObjectStore, ObjectStore, as_object_store


class _SdkShaped:
    async def upload_blob(self, name: str, data: bytes, **kwargs: Any) -> None:
        return None


def test_a_port_is_returned_unchanged() -> None:
    store = InMemoryObjectStore()
    assert as_object_store(store) is store


def test_an_sdk_shaped_container_is_wrapped() -> None:
    wrapped = as_object_store(_SdkShaped())
    assert isinstance(wrapped, ObjectStore)
    assert type(wrapped).__name__ == "AzureBlobObjectStore"


@pytest.mark.parametrize("bad", [object(), 3, "container", None])
def test_anything_else_is_a_type_error(bad: object) -> None:
    with pytest.raises(TypeError):
        as_object_store(bad)
