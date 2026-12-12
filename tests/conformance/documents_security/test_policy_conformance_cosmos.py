"""The shared policy checks on the Cosmos emulator (compose, ``integration``).

One database per test, deleted afterwards. Skipped when 127.0.0.1:8081 does not answer.
"""

from __future__ import annotations

import base64
import importlib.util
import socket
import sys
import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from azure.cosmos import PartitionKey
from neurosphere_core.auth.scope.cosmos_repository import CosmosPolicyRepository
from neurosphere_core.auth.scope.policy_admin_cosmos import CosmosPolicyAdminRepository
from neurosphere_core.clients import ClientLifetime, create_cosmos_client
from neurosphere_core.cloud import Settings
from neurosphere_core.stores.containers import container_spec

pytestmark = pytest.mark.integration


def _load_checks() -> ModuleType:
    name = "conformance_policy_checks_cosmos"
    path = Path(__file__).resolve().with_name("policy_checks.py")
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


checks: Any = _load_checks()

Repositories = tuple[CosmosPolicyAdminRepository, CosmosPolicyRepository]


def _emulator_up() -> bool:
    try:
        with socket.create_connection(("127.0.0.1", 8081), timeout=2):
            return True
    except OSError:
        return False


@pytest.fixture
async def repositories(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Repositories]:
    if not _emulator_up():
        pytest.skip("the Cosmos emulator is not reachable at 127.0.0.1:8081")
    monkeypatch.setenv("NS_ENV", "local")
    monkeypatch.setenv("NS_COSMOS_ENDPOINT", "http://127.0.0.1:8081")
    monkeypatch.setenv("NS_COSMOS_KEY", base64.b64encode(b"emulator-ignores-this").decode())
    name = f"ns_policy_conf_{uuid.uuid4().hex[:12]}"
    paths = container_spec("policy").partition_key_paths
    async with ClientLifetime() as lifetime:
        client = create_cosmos_client(Settings(env="local"), lifetime=lifetime)
        database = await client.create_database_if_not_exists(name)
        try:
            await database.create_container_if_not_exists(
                id="policy", partition_key=PartitionKey(path=paths[0])
            )
            yield (
                CosmosPolicyAdminRepository.from_client(client, database=name),
                CosmosPolicyRepository(client, database=name),
            )
        finally:
            await client.delete_database(name)


@pytest.mark.parametrize("name", sorted(checks.CHECKS))
async def test_cosmos_passes(name: str, repositories: Repositories) -> None:
    await checks.CHECKS[name](*repositories)
