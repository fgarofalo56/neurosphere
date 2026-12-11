"""In-memory object store: the strict conformance oracle for ``ObjectStore``.

Every operation is a single synchronous step with no ``await`` inside it, so concurrent asyncio
tasks cannot interleave within one operation (first-write-wins holds without a lock).
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Mapping
from types import MappingProxyType

from neurosphere_core.errors import NotFoundError
from neurosphere_core.objectstore.ports import ObjectInfo


def validate_metadata(metadata: Mapping[str, str] | None) -> dict[str, str]:
    """Return a copy; raise ValueError for non-ASCII text or non-lower-case keys."""
    checked: dict[str, str] = {}
    for key, value in (metadata or {}).items():
        if not key or not key.isascii() or key != key.lower():
            raise ValueError(f"metadata key must be non-empty ASCII lower-case: {key!r}")
        if not value.isascii():
            raise ValueError(f"metadata value for {key!r} must be ASCII")
        checked[key] = value
    return checked


def _check_name(name: str) -> None:
    if not name:
        raise ValueError("object name must not be empty")


class InMemoryObjectStore:
    def __init__(self) -> None:
        self._objects: dict[str, tuple[bytes, dict[str, str]]] = {}

    async def put_if_absent(
        self, name: str, data: bytes, *, metadata: Mapping[str, str] | None = None
    ) -> bool:
        _check_name(name)
        checked = validate_metadata(metadata)
        if name in self._objects:
            return False
        self._objects[name] = (bytes(data), checked)
        return True

    async def put(
        self, name: str, data: bytes, *, metadata: Mapping[str, str] | None = None
    ) -> None:
        _check_name(name)
        self._objects[name] = (bytes(data), validate_metadata(metadata))

    async def get(self, name: str) -> bytes:
        try:
            return self._objects[name][0]
        except KeyError:
            raise NotFoundError(f"object {name!r} not found") from None

    async def head(self, name: str) -> ObjectInfo | None:
        found = self._objects.get(name)
        return None if found is None else self._info(name, found, True)

    async def list(
        self, prefix: str, *, include_metadata: bool = True
    ) -> AsyncIterator[ObjectInfo]:
        snapshot = sorted((n, v) for n, v in self._objects.items() if n.startswith(prefix))
        for name, value in snapshot:
            yield self._info(name, value, include_metadata)

    async def delete(self, name: str) -> None:
        self._objects.pop(name, None)

    @staticmethod
    def _info(name: str, value: tuple[bytes, dict[str, str]], with_meta: bool) -> ObjectInfo:
        data, meta = value
        shown = MappingProxyType(dict(meta) if with_meta else {})
        return ObjectInfo(name=name, size=len(data), metadata=shown)
