"""GitHub Copilot estate connector (kind ``github_copilot``, PRP-123). Read-only.

Built signals: seat counts (REST seats listing) and organization usage aggregates (Copilot metrics
report API), both as counts only. Audit events are not built: ``copilot.*`` audit events cover
seat and policy administration, never interactions, and the endpoint details are unverified.
github.com only, Commercial only. Verified signals, permissions and availability:
``docs/connectors/verification/github-copilot.md``.
"""

from __future__ import annotations

from neurosphere_connector import ConnectorDescriptor, EstateConnector, RunContext, SettingSpec
from neurosphere_connector.manifest import build_manifest
from neurosphere_contracts.connectors.v1.connector_manifest import CredentialRef, Granularity

from neurosphere_connector_github_copilot.connector import (
    CREDENTIAL_NAME,
    GitHubCopilotConnector,
)
from neurosphere_connector_github_copilot.hosts import ALL_HOSTS

__all__ = ["DESCRIPTOR", "MANIFEST", "GitHubCopilotConnector"]

MANIFEST = build_manifest(
    name="github-copilot",
    version="1.0.0",
    capabilities=["usage_reports", "health_reporting"],
    supported_clouds=["commercial"],
    granularity=Granularity(time_grain="day", subject_level="tenant"),
    credential_refs=[
        # A placeholder declaration; the real reference is the stored config's ``credential``.
        CredentialRef(
            name=CREDENTIAL_NAME,
            vault_ref="https://ns-connectors.vault.azure.net/secrets/github-copilot-reader",
        )
    ],
)


def _build(_ctx: RunContext | None = None) -> EstateConnector:
    return GitHubCopilotConnector(MANIFEST)


DESCRIPTOR = ConnectorDescriptor(
    kind="github_copilot",
    display_name="GitHub Copilot",
    mode="read",
    status="built",
    not_built_reason=None,
    verification_file="docs/connectors/verification/github-copilot.md",
    supported_clouds=("commercial",),
    allowed_hosts=ALL_HOSTS,
    settings={
        "organization": SettingSpec(
            key="organization",
            type="string",
            required=True,
            description="GitHub organization login (github.com). It is a URL path segment; the "
            "token comes from the credential reference and needs the read:org scope.",
            max_length=39,
        ),
        "seats_enabled": SettingSpec(
            key="seats_enabled",
            type="boolean",
            description="Read seat counts (organization owner token). On unless false.",
        ),
        "usage_enabled": SettingSpec(
            key="usage_enabled",
            type="boolean",
            description="Read the organization usage metrics report. On unless false.",
        ),
    },
    default_interval_seconds=6 * 3600,
    min_interval_seconds=900,
    emits_events=False,
    credential_kinds=("key_vault_secret",),
    build=_build,
    conformance_factory=_build,
)
