"""ConnectorDescriptor validation, discovery of the ten estate scaffolds and NotBuiltConnector."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from importlib.metadata import entry_points
from typing import Any, cast

import pytest
from neurosphere_connector import (
    ConnectorDescriptor,
    EstateConnector,
    NotBuiltConnector,
    RunContext,
    RunResult,
    SettingSpec,
    check_connector_contract,
    not_built_descriptor,
)

EXPECTED_KINDS = {
    "entra_identity",
    "purview",
    "unity_catalog",
    "m365_copilot",
    "github_copilot",
    "cursor",
    "openai_enterprise",
    "anthropic_claude",
    "entra_shadow_ai",
    "github_issues",
}


def _make(**overrides: Any) -> ConnectorDescriptor:
    base = not_built_descriptor(
        kind="demo_kind", display_name="Demo", package_dir="demo", owner_prp="PRP-1"
    )
    fields: dict[str, Any] = {
        "kind": base.kind,
        "display_name": base.display_name,
        "mode": base.mode,
        "status": base.status,
        "not_built_reason": base.not_built_reason,
        "verification_file": base.verification_file,
        "supported_clouds": base.supported_clouds,
        "allowed_hosts": base.allowed_hosts,
        "settings": {},
        "default_interval_seconds": 600,
        "min_interval_seconds": 60,
        "emits_events": False,
        "credential_kinds": (),
        "build": base.build,
        "conformance_factory": base.conformance_factory,
    }
    fields.update(overrides)
    return ConnectorDescriptor(**fields)


def test_valid_descriptor_is_frozen_with_read_only_settings() -> None:
    d = _make(settings={"tenant_id": SettingSpec(key="tenant_id", type="string", required=True)})
    with pytest.raises(AttributeError):
        d.kind = "other"  # type: ignore[misc]
    with pytest.raises(TypeError):
        d.settings["x"] = SettingSpec(key="x", type="string")  # type: ignore[index]


@pytest.mark.parametrize(
    "overrides",
    [
        {"kind": "Bad-Kind"},
        {"kind": ""},
        {"mode": "readwrite"},
        {"status": "maybe"},
        {"status": "not_built", "not_built_reason": None},
        {"status": "built", "not_built_reason": "still a reason"},
        {"verification_file": "README.md"},
        {"supported_clouds": ()},
        {"supported_clouds": ("commercial", "commercial")},
        {"supported_clouds": ("mars",)},
        {"allowed_hosts": ("https://graph.microsoft.com",)},
        {"allowed_hosts": ("graph.microsoft.com/v1",)},
        {"allowed_hosts": ("graph.microsoft.com:443",)},
        {"allowed_hosts": ("*.microsoft.com",)},
        {"allowed_hosts": ("Graph.Microsoft.com",)},
        {"allowed_hosts": ("10.0.0.1",)},
        {"allowed_hosts": ("localhost",)},
        {"credential_kinds": ("password",)},
        {"min_interval_seconds": 700},
        {"min_interval_seconds": 0},
    ],
)
def test_descriptor_refuses_invalid_fields(overrides: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        _make(**overrides)


def test_built_descriptor_with_valid_hosts_and_credentials_is_accepted() -> None:
    d = _make(
        status="built",
        not_built_reason=None,
        allowed_hosts=("graph.microsoft.com", "api.github.com"),
        credential_kinds=("key_vault_secret", "managed_identity"),
    )
    assert d.status == "built"


def test_settings_map_key_must_match_spec_key() -> None:
    with pytest.raises(ValueError):
        _make(settings={"a": SettingSpec(key="b", type="string")})


@pytest.mark.parametrize(
    "key",
    [
        "Tenant",
        "1tenant",
        "tenant-id",
        "api_key",
        "tenant_token",
        "client_secret",
        "db_connection",
        "pseudonym_salt_uri",
        "producer_vault_uri",
        "prompt_text",
        "user_message",
        "request_body",
        "page_content",
        "completion",
    ],
)
def test_setting_spec_refuses_key(key: str) -> None:
    with pytest.raises(ValueError):
        SettingSpec(key=key, type="string")


def test_setting_spec_accepts_ordinary_keys_and_refuses_bad_bounds() -> None:
    for key in ("tenant_id", "organization_id", "enterprise_slug", "workspace_id"):
        SettingSpec(key=key, type="string")
    with pytest.raises(ValueError):
        SettingSpec(key="lookback_days", type="integer", min_value=9, max_value=1)
    with pytest.raises(ValueError):
        SettingSpec(key="tenant_id", type="string", min_value=1)
    with pytest.raises(ValueError):
        SettingSpec(key="tenant_id", type="string", max_length=513)
    with pytest.raises(ValueError):
        SettingSpec(key="tenant_id", type="float")  # type: ignore[arg-type]


def _discovered() -> dict[str, tuple[str, ConnectorDescriptor]]:
    out: dict[str, tuple[str, ConnectorDescriptor]] = {}
    for ep in entry_points(group="neurosphere.connectors"):
        out[ep.name] = (ep.value, cast("ConnectorDescriptor", ep.load()))
    return out


def test_discovery_finds_the_ten_estate_kinds_with_matching_entry_names() -> None:
    found = _discovered()
    assert EXPECTED_KINDS <= set(found)
    for name, (_value, descriptor) in found.items():
        assert descriptor.kind == name
    for kind in EXPECTED_KINDS:
        d = found[kind][1]
        assert d.status == "not_built"
        assert d.not_built_reason
        assert d.allowed_hosts == ()
        assert d.supported_clouds == ("commercial",)
        assert d.mode == ("write" if kind == "github_issues" else "read")


def test_every_scaffold_module_imports() -> None:
    import importlib

    for kind in EXPECTED_KINDS:
        module_name = _discovered()[kind][0].split(":", 1)[0]
        assert importlib.import_module(module_name).DESCRIPTOR.kind == kind


def test_github_issues_scaffold_claims_no_write_support() -> None:
    d = _discovered()["github_issues"][1]
    manifest = d.conformance_factory().manifest
    assert manifest.write_support.supported is False
    assert manifest.write_support.actions == []
    assert "action_execution" not in manifest.capabilities


class _FailingSink:
    """Any attribute use is a failure: a scaffold must call no sink."""

    def __getattr__(self, name: str) -> Callable[..., Any]:
        raise AssertionError(f"sink touched: {name}")

    def __call__(self, *_a: object, **_k: object) -> str:
        raise AssertionError("pseudonymize called")


async def test_not_built_collect_returns_reason_and_calls_no_sink() -> None:
    sink: Any = _FailingSink()
    for kind in sorted(EXPECTED_KINDS):
        descriptor = _discovered()[kind][1]
        ctx = RunContext(
            config=cast("Any", object()),
            credentials=cast("Any", object()),
            http=cast("Any", sink),
            usage=sink,
            inventory=sink,
            events=sink,
            pseudonymize=sink,
            clock=lambda: datetime(2026, 1, 1, tzinfo=UTC),
        )
        connector = descriptor.build(ctx)
        assert isinstance(connector, NotBuiltConnector)
        result = await connector.collect(ctx)
        assert isinstance(result, RunResult)
        assert result.reason == descriptor.not_built_reason
        assert result.coverage.expected_sources is None
        assert result.freshness.lag_ms is None


def test_run_context_refuses_content_mode_on() -> None:
    sink: Any = _FailingSink()
    with pytest.raises(ValueError):
        RunContext(
            config=cast("Any", object()),
            credentials=cast("Any", object()),
            http=sink,
            usage=sink,
            inventory=sink,
            events=sink,
            pseudonymize=sink,
            clock=lambda: datetime(2026, 1, 1, tzinfo=UTC),
            content_mode="on",  # type: ignore[arg-type]
        )


def test_run_context_extras_default_empty() -> None:
    sink: Any = _FailingSink()
    ctx = RunContext(
        config=cast("Any", object()),
        credentials=cast("Any", object()),
        http=sink,
        usage=sink,
        inventory=sink,
        events=sink,
        pseudonymize=sink,
        clock=lambda: datetime(2026, 1, 1, tzinfo=UTC),
    )
    assert dict(ctx.extras) == {}
    assert ctx.content_mode == "off"


@pytest.mark.parametrize("kind", sorted(EXPECTED_KINDS))
async def test_scaffold_passes_the_read_contract_kit(kind: str) -> None:
    connector: EstateConnector = _discovered()[kind][1].conformance_factory()
    violations = await check_connector_contract(connector)
    assert violations == [], [(v.code, v.message) for v in violations]
