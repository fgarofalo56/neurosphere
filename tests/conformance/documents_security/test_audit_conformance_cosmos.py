"""The shared audit checks on ``CosmosAuditStore`` and the compose Cosmos emulator.

``integration``; skipped when nothing answers at 127.0.0.1:8081. Every test gets its own database,
deleted afterwards. The emulator enforces no auth and ignores the key (G12).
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
from azure.cosmos.exceptions import CosmosResourceNotFoundError
from neurosphere_core.audit.cosmos_store import PARTITION_KEY_PATH, CosmosAuditStore
from neurosphere_core.clients import ClientLifetime, create_cosmos_client
from neurosphere_core.cloud import Settings

pytestmark = pytest.mark.integration

_CHECKS = Path(__file__).resolve().with_name("audit_checks.py")


def _load_checks() -> ModuleType:
    name = "conformance_audit_checks_cosmos"
    spec = importlib.util.spec_from_file_location(name, _CHECKS)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


checks: Any = _load_checks()


def _require_emulator() -> None:
    try:
        socket.create_connection(("127.0.0.1", 8081), timeout=2).close()
    except OSError:
        pytest.skip("the Cosmos emulator is not reachable at 127.0.0.1:8081")


@pytest.fixture
async def store(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[CosmosAuditStore]:
    _require_emulator()
    monkeypatch.setenv("NS_ENV", "local")
    monkeypatch.setenv("NS_COSMOS_ENDPOINT", "http://127.0.0.1:8081")
    monkeypatch.setenv("NS_COSMOS_KEY", base64.b64encode(b"emulator-ignores-this").decode())
    name = f"ns_audit_conf_{uuid.uuid4().hex[:12]}"
    async with ClientLifetime() as lifetime:
        client = create_cosmos_client(Settings(env="local"), lifetime=lifetime)
        database = await client.create_database_if_not_exists(name)
        try:
            for container in ("audit", "audit_tail"):
                await database.create_container_if_not_exists(
                    container, partition_key=PartitionKey(path=PARTITION_KEY_PATH)
                )
            yield CosmosAuditStore.from_client(
                client, database=name, container="audit", tail_container="audit_tail"
            )
        finally:
            await client.delete_database(name)


@pytest.mark.parametrize("name", sorted(checks.CHECKS))
async def test_audit_cosmos_passes(name: str, store: CosmosAuditStore) -> None:
    await checks.CHECKS[name](store)


async def test_cosmos_reports_a_missing_tail_with_the_sdk_error(store: CosmosAuditStore) -> None:
    """Not neutral, and not a conflict. ``AuditRepository`` fails closed on it."""
    with pytest.raises(CosmosResourceNotFoundError):
        await store.write_tail(checks.pointer(checks.new_chain(), 1), if_match='"unknown"')
