"""Anthropic Claude estate connector (kind ``anthropic_claude``, PRP-125). Read-only.

Built signals: daily usage and cost by model (Usage and Cost Analytics API, beta), workspace and
API key inventory as observed drafts (Admin API), daily Claude Code aggregates (Claude Code
Analytics API) and, opt-in, daily Compliance API Activity Feed counts by type. Never fetched:
conversation content and per-event audit records. api.anthropic.com only, Commercial only.
Verified signals, credentials and availability are in the verification file
``docs/connectors/verification/anthropic-claude.md``.
"""

from __future__ import annotations

from neurosphere_connector import ConnectorDescriptor, EstateConnector, RunContext, SettingSpec
from neurosphere_connector.manifest import build_manifest
from neurosphere_contracts.connectors.v1.connector_manifest import CredentialRef, Granularity

from neurosphere_connector_anthropic_claude.connector import (
    CREDENTIAL_NAME,
    AnthropicClaudeConnector,
)
from neurosphere_connector_anthropic_claude.hosts import ALL_HOSTS

__all__ = ["DESCRIPTOR", "MANIFEST", "AnthropicClaudeConnector"]

MANIFEST = build_manifest(
    name="anthropic-claude",
    version="1.0.0",
    capabilities=["usage_reports", "catalog_discovery", "health_reporting"],
    supported_clouds=["commercial"],
    granularity=Granularity(time_grain="day", subject_level="tenant"),
    credential_refs=[
        # A placeholder declaration; the real reference is the stored config's ``credential``.
        CredentialRef(
            name=CREDENTIAL_NAME,
            vault_ref="https://ns-connectors.vault.azure.net/secrets/anthropic-admin-reader",
        )
    ],
)


def _build(_ctx: RunContext | None = None) -> EstateConnector:
    return AnthropicClaudeConnector(MANIFEST)


def _flag(key: str, description: str) -> SettingSpec:
    return SettingSpec(key=key, type="boolean", description=description)


DESCRIPTOR = ConnectorDescriptor(
    kind="anthropic_claude",
    display_name="Anthropic Claude",
    mode="read",
    status="built",
    not_built_reason=None,
    verification_file="docs/connectors/verification/anthropic-claude.md",
    supported_clouds=("commercial",),
    allowed_hosts=ALL_HOSTS,
    settings={
        "usage_enabled": _flag(
            "usage_enabled", "Read daily token and request counts by model. On unless false."
        ),
        "cost_enabled": _flag("cost_enabled", "Read daily USD cost by model. On unless false."),
        "inventory_enabled": _flag(
            "inventory_enabled",
            "Read workspaces and API keys (Console organizations only). On unless false.",
        ),
        "claude_code_enabled": _flag(
            "claude_code_enabled",
            "Read daily Claude Code aggregates (Console-authenticated use). On unless false.",
        ),
        "compliance_enabled": _flag(
            "compliance_enabled",
            "Read daily Compliance API Activity Feed counts by type. Off unless true; the "
            "Compliance API must be enabled and the key must carry read:compliance_activities.",
        ),
    },
    default_interval_seconds=6 * 3600,
    min_interval_seconds=900,
    emits_events=False,
    credential_kinds=("key_vault_secret",),
    build=_build,
    conformance_factory=_build,
)
