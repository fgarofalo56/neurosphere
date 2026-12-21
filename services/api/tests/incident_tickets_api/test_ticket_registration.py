"""PRP-133 item 5: ``register_write_targets`` (worker and API) registers ``github-issues`` from
``NS_TICKETS_GITHUB_*``, Commercial only, and ``ticket_create`` resolves to it."""

from __future__ import annotations

import pytest
from neurosphere_connector.write import WriteTargetRegistry
from neurosphere_core.actions.targets import (
    ACTION_CONNECTORS,
    GITHUB_ISSUES_CONNECTOR,
    resolve_write_target,
)
from neurosphere_core.clients import ClientLifetime
from neurosphere_core.cloud import CloudName, Settings
from neurosphere_workers.runtime.factories import register_write_targets
from neurosphere_workers.runtime.settings import ApimWriteSettings, FoundryWriteSettings
from ticket_api_support import REPOSITORY, VAULT_REF  # pyright: ignore[reportMissingImports]


def _env(monkeypatch: pytest.MonkeyPatch, **extra: str) -> None:
    for name in (
        "NS_LINEAGE_PUSH_ENABLED",
        "NS_PLATFORM_CONTROL_ENABLED",
        "NS_TICKETS_GITHUB_HOST",
        "NS_TICKETS_GITHUB_ENTERPRISE_SERVER",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("NS_TICKETS_GITHUB_ENABLED", "true")
    monkeypatch.setenv("NS_TICKETS_GITHUB_REPOSITORY", REPOSITORY)
    monkeypatch.setenv("NS_TICKETS_GITHUB_CREDENTIAL_URI", VAULT_REF)
    for key, value in extra.items():
        monkeypatch.setenv(key, value)


async def _register(cloud: CloudName) -> WriteTargetRegistry:
    registry = WriteTargetRegistry()
    async with ClientLifetime() as lifetime:
        await register_write_targets(
            registry,
            settings=Settings(env="local", cloud=cloud),
            customer_id=None,
            lifetime=lifetime,
            foundry=FoundryWriteSettings(enabled=False),
            apim=ApimWriteSettings(enabled=False),
        )
    return registry


def test_the_kind_maps_to_the_connector() -> None:
    assert ACTION_CONNECTORS["ticket_create"] == GITHUB_ISSUES_CONNECTOR == "github-issues"


async def test_commercial_registers_and_the_kind_resolves(monkeypatch: pytest.MonkeyPatch) -> None:
    _env(monkeypatch)
    registry = await _register(CloudName.COMMERCIAL)
    assert GITHUB_ISSUES_CONNECTOR in registry.names()
    assert resolve_write_target(registry, "ticket_create") is not None


async def test_government_never_registers(monkeypatch: pytest.MonkeyPatch) -> None:
    _env(monkeypatch)
    registry = await _register(CloudName.GOVERNMENT)
    assert GITHUB_ISSUES_CONNECTOR not in registry.names()
    assert resolve_write_target(registry, "ticket_create") is None


async def test_off_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    _env(monkeypatch, NS_TICKETS_GITHUB_ENABLED="false")
    registry = await _register(CloudName.COMMERCIAL)
    assert resolve_write_target(registry, "ticket_create") is None


async def test_an_unverified_host_is_skipped(monkeypatch: pytest.MonkeyPatch) -> None:
    _env(monkeypatch, NS_TICKETS_GITHUB_HOST="api.github.com.attacker.test")
    registry = await _register(CloudName.COMMERCIAL)
    assert GITHUB_ISSUES_CONNECTOR not in registry.names()
