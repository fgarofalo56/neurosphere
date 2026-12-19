"""Entra identity estate connector (kind ``entra_identity``, PRP-118).

Reads, for the run-as identities in scope only, their service principal, app role assignments,
optionally delegated permission grants and directory roles (Microsoft Graph v1.0) and Azure role
assignments at operator-authorized scopes (ARM). Verified signals, permissions and per-cloud hosts:
``docs/connectors/verification/entra-identity.md``.
"""

from __future__ import annotations

from neurosphere_connector import ConnectorDescriptor, EstateConnector, RunContext, SettingSpec
from neurosphere_connector.manifest import build_manifest
from neurosphere_contracts.connectors.v1.connector_manifest import Granularity

from neurosphere_connector_entra_identity.connector import EntraIdentityConnector
from neurosphere_connector_entra_identity.hosts import ALL_HOSTS, ALL_TOKEN_SCOPES

__all__ = ["DESCRIPTOR", "MANIFEST", "EntraIdentityConnector"]

MANIFEST = build_manifest(
    name="entra-identity",
    version="1.0.0",
    capabilities=["catalog_discovery", "health_reporting"],
    supported_clouds=["commercial", "government"],
    granularity=Granularity(time_grain="unknown", subject_level="principal"),
    auth_mode="managed_identity",
)


def _build(_ctx: RunContext | None = None) -> EstateConnector:
    return EntraIdentityConnector(MANIFEST)


DESCRIPTOR = ConnectorDescriptor(
    kind="entra_identity",
    display_name="Entra identity",
    mode="read",
    status="built",
    not_built_reason=None,
    verification_file="docs/connectors/verification/entra-identity.md",
    supported_clouds=("commercial", "government"),
    allowed_hosts=ALL_HOSTS,
    settings={
        "tenant_id": SettingSpec(
            key="tenant_id",
            type="string",
            description="Entra tenant id the identities live in (recorded for the runbook; "
            "tokens come from the managed identity).",
            max_length=64,
        ),
        "arm_scopes": SettingSpec(
            key="arm_scopes",
            type="string",
            description="Comma-separated subscription, resource group or management group ids "
            "whose Azure role assignments are read (at most 16). Empty: none.",
            max_length=512,
        ),
        "include_directory_roles": SettingSpec(
            key="include_directory_roles",
            type="boolean",
            description="Read directory role membership (needs RoleManagement.Read.Directory).",
        ),
        "include_delegated_grants": SettingSpec(
            key="include_delegated_grants",
            type="boolean",
            description="Read delegated permission grants (needs Directory.Read.All, which "
            "reads the whole directory).",
        ),
    },
    default_interval_seconds=6 * 3600,
    min_interval_seconds=900,
    emits_events=False,
    credential_kinds=("managed_identity",),
    build=_build,
    conformance_factory=_build,
    token_scopes=ALL_TOKEN_SCOPES,
)
