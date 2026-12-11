"""Azure Blob adapter for the neutral ``ObjectStore`` port (PRP-88 item 3).

An adapter path: it may import Azure. The container client is INJECTED (the aio ``ContainerClient``
in production, an SDK-shaped fake in tests); this module never builds one.

Mapping: ``put_if_absent`` is ``upload_blob(overwrite=False)`` with ``ResourceExistsError`` meaning
False; a missing blob on ``get`` is ``NotFoundError``; throttling (408/429), 5xx and transport
failures are ``DependencyTransientError``; 401/403 are ``ForbiddenError`` (the shared Azure
translator, ``neurosphere_core.platform.azure.errors``). Messages never echo SDK text.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator, Mapping
from contextlib import contextmanager
from types import MappingProxyType
from typing import Any

from azure.core.exceptions import ResourceExistsError, ResourceNotFoundError

from neurosphere_core.clients.errors import translate_sdk_error
from neurosphere_core.errors import (
    DependencyTransientError,
    NeuroSphereError,
    NotFoundError,
    RateLimitedError,
)
from neurosphere_core.objectstore.memory import validate_metadata
from neurosphere_core.objectstore.ports import ObjectInfo

__all__ = ["AzureBlobObjectStore"]


@contextmanager
def _translated() -> Iterator[None]:
    """Re-raise mapped SDK failures as taxonomy errors; throttling is a transient dependency."""
    try:
        yield
    except NeuroSphereError:
        raise
    except Exception as exc:
        mapped = translate_sdk_error(exc)
        if mapped is None:
            raise
        if isinstance(mapped, RateLimitedError):
            raise DependencyTransientError(
                "dependency throttled the request", reason="throttled"
            ) from exc
        raise mapped from exc


def _check_name(name: str) -> None:
    if not name:
        raise ValueError("object name must not be empty")


def _info(name: str, size: object, metadata: Mapping[str, str] | None) -> ObjectInfo:
    return ObjectInfo(
        name=name,
        size=size if isinstance(size, int) else 0,
        metadata=MappingProxyType(dict(metadata or {})),
    )


class AzureBlobObjectStore:
    """``ObjectStore`` over one blob container."""

    def __init__(self, container: Any) -> None:
        self._container = container

    async def put_if_absent(
        self, name: str, data: bytes, *, metadata: Mapping[str, str] | None = None
    ) -> bool:
        _check_name(name)
        meta = validate_metadata(metadata)
        try:
            with _translated():
                await self._container.upload_blob(
                    name, data, overwrite=False, metadata=meta or None
                )
        except ResourceExistsError:
            return False
        return True

    async def put(
        self, name: str, data: bytes, *, metadata: Mapping[str, str] | None = None
    ) -> None:
        _check_name(name)
        meta = validate_metadata(metadata)
        with _translated():
            await self._container.upload_blob(name, data, overwrite=True, metadata=meta or None)

    async def get(self, name: str) -> bytes:
        try:
            with _translated():
                stream = await self._container.download_blob(name)
                data = await stream.readall()
        except ResourceNotFoundError:
            raise NotFoundError(f"object {name!r} not found") from None
        return bytes(data)

    async def head(self, name: str) -> ObjectInfo | None:
        try:
            with _translated():
                props = await self._container.get_blob_client(name).get_blob_properties()
        except ResourceNotFoundError:
            return None
        if isinstance(props, Mapping):
            return _info(name, props.get("size"), props.get("metadata"))
        return _info(name, getattr(props, "size", None), getattr(props, "metadata", None))

    async def list(
        self, prefix: str, *, include_metadata: bool = True
    ) -> AsyncIterator[ObjectInfo]:
        with _translated():
            if include_metadata:
                pager = self._container.list_blobs(name_starts_with=prefix, include=["metadata"])
            else:
                pager = self._container.list_blobs(name_starts_with=prefix)
            async for item in pager:
                meta = getattr(item, "metadata", None) if include_metadata else None
                yield _info(str(item.name), getattr(item, "size", None), meta)

    async def delete(self, name: str) -> None:
        try:
            with _translated():
                await self._container.get_blob_client(name).delete_blob()
        except ResourceNotFoundError:
            return
