"""PRP-88 item 3: the shared ObjectStore checks run against ``AzureBlobObjectStore``.

The container is an in-process fake of the ``ContainerClient`` slice that raises the real Azure
exception types, so the adapter's mapping is exercised without an emulator. The Azurite run of the
same table is ``test_objectstore_azure_blob.py`` (``integration``).
"""

from __future__ import annotations

import importlib.util
import sys
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from azure.core.exceptions import ResourceExistsError, ResourceNotFoundError
from neurosphere_core.objectstore import ObjectStore
from neurosphere_core.platform.azure.objectstore import AzureBlobObjectStore

_CHECKS = Path(__file__).resolve().with_name("checks.py")


def _load_checks() -> ModuleType:
    name = "conformance_objectstore_checks_azure_fake"
    spec = importlib.util.spec_from_file_location(name, _CHECKS)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


checks: Any = _load_checks()


@dataclass
class _Props:
    name: str
    size: int
    metadata: dict[str, str]


class _Download:
    def __init__(self, data: bytes) -> None:
        self._data = data

    async def readall(self) -> bytes:
        return self._data


class _BlobClient:
    def __init__(self, fake: FakeSdkContainer, name: str) -> None:
        self._fake = fake
        self._name = name

    async def get_blob_properties(self) -> _Props:
        found = self._fake.blobs.get(self._name)
        if found is None:
            raise ResourceNotFoundError("missing")
        return _Props(self._name, len(found[0]), dict(found[1]))

    async def delete_blob(self) -> None:
        if self._fake.blobs.pop(self._name, None) is None:
            raise ResourceNotFoundError("missing")


class FakeSdkContainer:
    """The ``ContainerClient`` slice the adapter uses, with the SDK's observable semantics."""

    def __init__(self) -> None:
        self.blobs: dict[str, tuple[bytes, dict[str, str]]] = {}

    async def upload_blob(
        self,
        name: str,
        data: bytes,
        *,
        overwrite: bool = False,
        metadata: Mapping[str, str] | None = None,
    ) -> None:
        if name in self.blobs and not overwrite:
            raise ResourceExistsError("exists")
        self.blobs[name] = (bytes(data), dict(metadata or {}))

    async def download_blob(self, blob: str) -> _Download:
        found = self.blobs.get(blob)
        if found is None:
            raise ResourceNotFoundError("missing")
        return _Download(found[0])

    def get_blob_client(self, blob: str) -> _BlobClient:
        return _BlobClient(self, blob)

    def list_blobs(
        self, name_starts_with: str | None = None, include: list[str] | None = None
    ) -> AsyncIterator[_Props]:
        async def gen() -> AsyncIterator[_Props]:
            for name in sorted(self.blobs):
                if name_starts_with is None or name.startswith(name_starts_with):
                    data, meta = self.blobs[name]
                    yield _Props(name, len(data), dict(meta) if include else {})

        return gen()


def _factory() -> ObjectStore:
    return AzureBlobObjectStore(FakeSdkContainer())


def test_adapter_satisfies_the_protocol() -> None:
    assert isinstance(_factory(), ObjectStore)


@pytest.mark.parametrize("name", sorted(checks.CHECKS))
async def test_azure_adapter_passes(name: str) -> None:
    await checks.CHECKS[name](_factory)
