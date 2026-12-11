"""Neutral object-store port (PRP-88 item 2).

Vendor-neutral: no ``azure*`` imports. Adapters (Azure Blob, S3, GCS) implement ``ObjectStore``.

Contract:

* ``put_if_absent`` is first-write-wins: True when this call created the object, False when it
  already existed (the stored bytes and metadata are untouched). Concurrent callers see exactly one
  True.
* ``get`` of a missing name raises ``neurosphere_core.errors.NotFoundError``; ``delete`` of a
  missing name is a no-op; ``head`` returns None.
* ``list`` yields objects whose name starts with ``prefix`` in lexicographic name order, however
  many there are. ``include_metadata=False`` may return an empty ``metadata`` (cheaper listing).
* Metadata is ASCII ``str -> str`` with lower-case keys (S3, GCS and Azure restrict it differently;
  this is the common subset). ``InMemoryObjectStore`` rejects violations with ``ValueError``.
* Adapters raise taxonomy errors (``DependencyTransientError``, ``ForbiddenError``,
  ``NotFoundError``) rather than SDK exceptions.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable


@dataclass(frozen=True, slots=True)
class ObjectInfo:
    name: str
    size: int
    metadata: Mapping[str, str] = field(default_factory=dict[str, str])


@runtime_checkable
class ObjectStore(Protocol):
    async def put_if_absent(
        self, name: str, data: bytes, *, metadata: Mapping[str, str] | None = None
    ) -> bool: ...

    async def put(
        self, name: str, data: bytes, *, metadata: Mapping[str, str] | None = None
    ) -> None: ...

    async def get(self, name: str) -> bytes: ...

    async def head(self, name: str) -> ObjectInfo | None: ...

    def list(self, prefix: str, *, include_metadata: bool = True) -> AsyncIterator[ObjectInfo]: ...

    async def delete(self, name: str) -> None: ...
