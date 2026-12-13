"""The shared admin config checks on the Cosmos store and the compose Cosmos emulator.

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
from functools import partial
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from neurosphere_core.admin import CosmosAdminConfigRepository, create_admin_config_container
from neurosphere_core.clients import ClientLifetime, create_cosmos_client
from neurosphere_core.cloud import Settings

pytestmark = pytest.mark.integration

_CHECKS = Path(__file__).resolve().with_name("admin_config_checks.py")


def _load_checks() -> ModuleType:
    name = "conformance_admin_config_checks_cosmos"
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
async def make(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Any]:
    _require_emulator()
    monkeypatch.setenv("NS_ENV", "local")
    monkeypatch.setenv("NS_COSMOS_ENDPOINT", "http://127.0.0.1:8081")
    monkeypatch.setenv("NS_COSMOS_KEY", base64.b64encode(b"emulator-ignores-this").decode())
    name = f"ns_admin_conf_{uuid.uuid4().hex[:12]}"
    async with ClientLifetime() as lifetime:
        client = create_cosmos_client(Settings(env="local"), lifetime=lifetime)
        database = await client.create_database_if_not_exists(name)
        try:
            container = await create_admin_config_container(database)
            yield partial(CosmosAdminConfigRepository, container)
        finally:
            await client.delete_database(name)


#: The vNext emulator returns a bare ``_etag``; the Cosmos DB service returns it in double quotes.
#: The admin routes quote a bare etag and do not strip the quotes from ``If-Match`` again.
_EMULATOR_BARE_ETAG = "etag_survives_the_http_headers"


def _cases() -> list[Any]:
    quirk = pytest.mark.xfail(strict=True, reason="the emulator returns etags without quotes")
    return [
        pytest.param(name, marks=quirk) if name == _EMULATOR_BARE_ETAG else name
        for name in sorted(checks.CHECKS)
    ]


@pytest.mark.parametrize("name", _cases())
async def test_admin_config_cosmos_passes(name: str, make: Any) -> None:
    await checks.CHECKS[name](make)
