"""build_lineage_push_targets: off by default, Unity only with a transport, never Government or
Purview; register_write_targets reaches it (PRP-121 items 5 and 6)."""

from __future__ import annotations

import logging

import pytest
from neurosphere_connector.write import WriteTargetRegistry
from neurosphere_core.actions.targets import (
    PURVIEW_LINEAGE_CONNECTOR,
    UNITY_LINEAGE_CONNECTOR,
    connector_names_for,
)
from neurosphere_workers.actions.lineage_push import (
    LINEAGE_PUSH_DISABLED,
    PURVIEW_RETIRING,
    UNITY_GOVERNMENT,
    UNITY_REST_UNVERIFIED,
    UNITY_WORKSPACE_INVALID,
    LineagePushSettings,
    build_lineage_push_targets,
    unavailable_reason,
)

from .lineage_target_support import HOST, FakeUnityLineage

ON = LineagePushSettings(enabled=True, unity_workspace_host=HOST)


def test_off_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NS_LINEAGE_PUSH_ENABLED", raising=False)
    assert LineagePushSettings().enabled is False
    registry = WriteTargetRegistry()
    assert (
        build_lineage_push_targets(registry, cloud="commercial", unity_api=FakeUnityLineage()) == ()
    )
    assert registry.names() == ()


def test_enabled_without_a_verified_transport_registers_nothing(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING)
    registry = WriteTargetRegistry()
    assert build_lineage_push_targets(registry, cloud="commercial", settings=ON) == ()
    assert UNITY_REST_UNVERIFIED in caplog.text
    assert HOST not in caplog.text


def test_enabled_with_a_transport_registers_unity_only() -> None:
    registry = WriteTargetRegistry()
    names = build_lineage_push_targets(
        registry, cloud="commercial", settings=ON, unity_api=FakeUnityLineage()
    )
    assert names == (UNITY_LINEAGE_CONNECTOR,)
    assert registry.holds(UNITY_LINEAGE_CONNECTOR)
    assert not registry.holds(PURVIEW_LINEAGE_CONNECTOR)
    again = build_lineage_push_targets(
        registry, cloud="commercial", settings=ON, unity_api=FakeUnityLineage()
    )
    assert again == ()


def test_government_never_registers() -> None:
    registry = WriteTargetRegistry()
    names = build_lineage_push_targets(
        registry, cloud="government", settings=ON, unity_api=FakeUnityLineage()
    )
    assert names == () and registry.names() == ()


@pytest.mark.parametrize("host", [None, "evil.example", "adb-1.azuredatabricks.net.evil.example"])
def test_a_bad_workspace_host_registers_nothing(host: str | None) -> None:
    registry = WriteTargetRegistry()
    settings = LineagePushSettings(enabled=True, unity_workspace_host=host)
    names = build_lineage_push_targets(
        registry, cloud="commercial", settings=settings, unity_api=FakeUnityLineage()
    )
    assert names == ()


def test_reasons_per_system() -> None:
    off = LineagePushSettings()
    assert unavailable_reason("purview", cloud="commercial", settings=ON) == PURVIEW_RETIRING
    assert unavailable_reason("unity_catalog", cloud="commercial", settings=off) == (
        LINEAGE_PUSH_DISABLED
    )
    assert unavailable_reason("unity_catalog", cloud="government", settings=ON) == UNITY_GOVERNMENT
    bad = LineagePushSettings(enabled=True)
    assert unavailable_reason("unity_catalog", cloud="commercial", settings=bad) == (
        UNITY_WORKSPACE_INVALID
    )
    assert unavailable_reason("unity_catalog", cloud="commercial", settings=ON) == (
        UNITY_REST_UNVERIFIED
    )
    present = unavailable_reason(
        "unity_catalog", cloud="commercial", settings=ON, unity_api_present=True
    )
    assert present is None


def test_the_purview_override_applies_only_to_lineage_push() -> None:
    assert PURVIEW_LINEAGE_CONNECTOR in connector_names_for("lineage_push")
    assert PURVIEW_LINEAGE_CONNECTOR not in connector_names_for("grant_publish")
    assert UNITY_LINEAGE_CONNECTOR in connector_names_for("lineage_push")


async def test_register_write_targets_calls_the_builder(monkeypatch: pytest.MonkeyPatch) -> None:
    from neurosphere_core.clients import ClientLifetime
    from neurosphere_core.cloud import CloudName, Settings
    from neurosphere_workers.actions import lineage_push as module
    from neurosphere_workers.runtime.factories import register_write_targets
    from neurosphere_workers.runtime.settings import ApimWriteSettings, FoundryWriteSettings

    seen: list[str] = []

    def spy(registry: WriteTargetRegistry, *, cloud: str, **_: object) -> tuple[str, ...]:
        seen.append(cloud)
        return ()

    monkeypatch.setattr(module, "build_lineage_push_targets", spy)
    async with ClientLifetime() as lifetime:
        await register_write_targets(
            WriteTargetRegistry(),
            settings=Settings(env="local", cloud=CloudName.COMMERCIAL),
            customer_id=None,
            lifetime=lifetime,
            foundry=FoundryWriteSettings(enabled=False),
            apim=ApimWriteSettings(enabled=False),
        )
    assert seen == ["commercial"]
