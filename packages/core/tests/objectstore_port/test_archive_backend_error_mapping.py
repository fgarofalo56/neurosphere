"""PRP-88 item 3 rework: the archive backend restamps every store failure.

Before the object-store port the backend turned any non-taxonomy SDK error (a raw 403 included)
into ``DependencyTransientError(reason="archive_store_unavailable")``. The Azure adapter now maps
401/403 to ``ForbiddenError``; the backend must still surface the transient reason code.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import pytest
from azure.core.exceptions import HttpResponseError
from neurosphere_core.errors import DependencyTransientError, NeuroSphereError
from neurosphere_core.lifecycle.archive_backend import ArchiveLifecycleBackend

CUSTOMER = "cust"
RECORD = f"{CUSTOMER}/_none/2026/01/02/doc1.json.gz"


class _Response:
    def __init__(self, status_code: int) -> None:
        self.status_code = status_code
        self.reason = "x"
        self.headers: dict[str, str] = {}

    def text(self) -> str:
        return ""


def _http_error(status: int) -> HttpResponseError:
    return HttpResponseError(message="sdk", response=_Response(status))  # type: ignore[arg-type]


def _fail(exc: BaseException) -> None:
    raise exc


class _BlobClient:
    def __init__(self, exc: BaseException) -> None:
        self._exc = exc

    async def get_blob_properties(self) -> Any:
        _fail(self._exc)

    async def delete_blob(self, **kwargs: Any) -> None:
        _fail(self._exc)


class _Container:
    def __init__(self, exc: BaseException) -> None:
        self._exc = exc

    def get_blob_client(self, blob: str, *args: Any, **kwargs: Any) -> _BlobClient:
        return _BlobClient(self._exc)

    async def list_blobs(
        self, name_starts_with: str | None = None, **kw: Any
    ) -> AsyncIterator[Any]:
        _fail(self._exc)
        yield None  # pragma: no cover - makes this an async generator


async def _call(backend: ArchiveLifecycleBackend, op: str) -> None:
    if op == "read":
        await backend.read(RECORD)
    elif op == "project":
        await backend.project(RECORD)
    elif op == "remove":
        await backend.remove(RECORD)
    else:
        await backend.page("archive_event", 10, None)


@pytest.mark.parametrize("op", ["read", "project", "remove", "page"])
@pytest.mark.parametrize("status", [403, 401, 503, 412])
async def test_sdk_http_errors_surface_as_archive_store_unavailable(op: str, status: int) -> None:
    backend = ArchiveLifecycleBackend(_Container(_http_error(status)), customer_id=CUSTOMER)
    with pytest.raises(DependencyTransientError) as info:
        await _call(backend, op)
    assert info.value.reason == "archive_store_unavailable"
    assert isinstance(info.value.__cause__, NeuroSphereError | HttpResponseError)


@pytest.mark.parametrize("op", ["read", "remove", "page"])
async def test_raw_errors_surface_as_archive_store_unavailable(op: str) -> None:
    backend = ArchiveLifecycleBackend(_Container(RuntimeError("boom")), customer_id=CUSTOMER)
    with pytest.raises(DependencyTransientError) as info:
        await _call(backend, op)
    assert info.value.reason == "archive_store_unavailable"


class _RaisingStore:
    """An ObjectStore-shaped store that raises a taxonomy error with no SDK cause."""

    def __init__(self, exc: NeuroSphereError) -> None:
        self._exc = exc

    async def put_if_absent(self, *a: Any, **k: Any) -> bool:
        return True

    async def put(self, *a: Any, **k: Any) -> None:
        return None

    async def get(self, name: str) -> bytes:
        return b""

    async def head(self, name: str) -> Any:
        _fail(self._exc)

    def list(self, prefix: str, *, include_metadata: bool = True) -> AsyncIterator[Any]:
        raise NotImplementedError

    async def delete(self, name: str) -> None:
        _fail(self._exc)


async def test_backend_raised_taxonomy_error_without_cause_passes_through() -> None:
    from neurosphere_core.errors import ForbiddenError

    original = ForbiddenError("nope")
    backend = ArchiveLifecycleBackend(_RaisingStore(original), customer_id=CUSTOMER)  # type: ignore[arg-type]
    with pytest.raises(ForbiddenError) as info:
        await backend.read(RECORD)
    assert info.value is original
