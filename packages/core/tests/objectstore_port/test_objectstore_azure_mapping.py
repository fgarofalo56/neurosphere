"""PRP-88 item 3: how ``AzureBlobObjectStore`` maps SDK failures to results and the taxonomy."""

from __future__ import annotations

from typing import Any

import pytest
from azure.core.exceptions import (
    HttpResponseError,
    ResourceExistsError,
    ResourceNotFoundError,
    ServiceRequestError,
)
from neurosphere_core.errors import DependencyTransientError, ForbiddenError, NotFoundError
from neurosphere_core.platform.azure.objectstore import AzureBlobObjectStore


def _http(status: int) -> HttpResponseError:
    err = HttpResponseError("sdk detail that must not leak")
    err.status_code = status
    return err


class _Failing:
    """Every call raises ``exc``."""

    def __init__(self, exc: Exception) -> None:
        self._exc = exc

    async def upload_blob(self, *args: Any, **kwargs: Any) -> None:
        raise self._exc

    async def download_blob(self, *args: Any, **kwargs: Any) -> Any:
        raise self._exc

    def get_blob_client(self, name: str) -> _Failing:
        return self

    async def get_blob_properties(self) -> Any:
        raise self._exc

    async def delete_blob(self) -> None:
        raise self._exc

    def list_blobs(self, *args: Any, **kwargs: Any) -> Any:
        raise self._exc


async def test_exists_is_false_not_an_error() -> None:
    store = AzureBlobObjectStore(_Failing(ResourceExistsError("exists")))
    assert await store.put_if_absent("k", b"x") is False


async def test_put_does_not_swallow_exists() -> None:
    store = AzureBlobObjectStore(_Failing(ResourceExistsError("exists")))
    with pytest.raises(ResourceExistsError):
        await store.put("k", b"x")


async def test_not_found_maps_per_operation() -> None:
    store = AzureBlobObjectStore(_Failing(ResourceNotFoundError("gone")))
    with pytest.raises(NotFoundError):
        await store.get("k")
    assert await store.head("k") is None
    await store.delete("k")


@pytest.mark.parametrize("status", [429, 500, 503])
async def test_throttling_and_5xx_are_transient(status: int) -> None:
    store = AzureBlobObjectStore(_Failing(_http(status)))
    with pytest.raises(DependencyTransientError) as err:
        await store.put_if_absent("k", b"x")
    assert "sdk detail" not in str(err.value)
    with pytest.raises(DependencyTransientError):
        await store.get("k")
    with pytest.raises(DependencyTransientError):
        await store.head("k")


async def test_transport_failure_is_transient() -> None:
    store = AzureBlobObjectStore(_Failing(ServiceRequestError("no route")))
    with pytest.raises(DependencyTransientError):
        await store.put("k", b"x")


async def test_403_is_forbidden_everywhere() -> None:
    store = AzureBlobObjectStore(_Failing(_http(403)))
    with pytest.raises(ForbiddenError):
        await store.put_if_absent("k", b"x")
    with pytest.raises(ForbiddenError):
        await store.get("k")
    with pytest.raises(ForbiddenError):
        await store.delete("k")
    with pytest.raises(ForbiddenError):
        _ = [i async for i in store.list("p")]


async def test_unmapped_errors_pass_through() -> None:
    store = AzureBlobObjectStore(_Failing(_http(400)))
    with pytest.raises(HttpResponseError):
        await store.put("k", b"x")
