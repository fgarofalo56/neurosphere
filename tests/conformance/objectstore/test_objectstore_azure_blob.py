"""PRP-88 item 3: the shared ObjectStore checks against Azurite (compose, ``integration``).

Uses the Azure Storage development account (the SDK's well-known emulator identity, resolved from
``UseDevelopmentStorage=true``) at 127.0.0.1:10000. One unique container per check, deleted after.
Skipped when Azurite does not answer.
"""

from __future__ import annotations

import importlib.util
import socket
import sys
import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from azure.storage.blob.aio import ContainerClient
from neurosphere_core.objectstore import ObjectStore
from neurosphere_core.platform.azure.objectstore import AzureBlobObjectStore

pytestmark = pytest.mark.integration

_CHECKS = Path(__file__).resolve().with_name("checks.py")
_AZURITE_SHORTHAND = "UseDevelopmentStorage=true;"


def _load_checks() -> ModuleType:
    name = "conformance_objectstore_checks_azurite"
    spec = importlib.util.spec_from_file_location(name, _CHECKS)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


checks: Any = _load_checks()


def _azurite_up() -> bool:
    try:
        with socket.create_connection(("127.0.0.1", 10000), timeout=2):
            return True
    except OSError:
        return False


@pytest.fixture
async def container() -> AsyncIterator[ContainerClient]:
    if not _azurite_up():
        pytest.skip("Azurite is not reachable at 127.0.0.1:10000 (docker compose up -d --wait)")
    client = ContainerClient.from_connection_string(
        _AZURITE_SHORTHAND, f"ns-os-{uuid.uuid4().hex[:16]}"
    )
    async with client:
        await client.create_container()
        try:
            yield client
        finally:
            await client.delete_container()


@pytest.mark.parametrize("name", sorted(checks.CHECKS))
async def test_azurite_passes(name: str, container: ContainerClient) -> None:
    def factory() -> ObjectStore:
        return AzureBlobObjectStore(container)

    await checks.CHECKS[name](factory)
