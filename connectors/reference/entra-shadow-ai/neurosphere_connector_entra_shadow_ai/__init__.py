"""Entra shadow-AI discovery estate connector (kind ``entra_shadow_ai``, PRP-126). Read-only.

Built sources: Microsoft Graph v1.0 sign-in logs (interactive and federated sign-ins) and delegated
permission grants, both reduced to per-application, per-day counts for the known AI application
list (``known_ai_apps.yaml``) plus customer additions and exclusions. Cloud-app discovery is not
built (Defender for Cloud Apps discovered apps are documented on Graph beta only). Commercial and
Government (US Gov L4). Verified sources, permissions and availability:
``docs/connectors/verification/entra-shadow-ai.md``.
"""

from __future__ import annotations

from neurosphere_connector import ConnectorDescriptor, EstateConnector, RunContext, SettingSpec
from neurosphere_connector.manifest import build_manifest
from neurosphere_contracts.connectors.v1.connector_manifest import Granularity

from neurosphere_connector_entra_shadow_ai.connector import EntraShadowAiConnector
from neurosphere_connector_entra_shadow_ai.hosts import ALL_HOSTS, ALL_TOKEN_SCOPES

__all__ = ["DESCRIPTOR", "MANIFEST", "EntraShadowAiConnector"]

MANIFEST = build_manifest(
    name="entra-shadow-ai",
    version="1.0.0",
    capabilities=["usage_reports", "health_reporting"],
    supported_clouds=["commercial", "government"],
    granularity=Granularity(time_grain="day", subject_level="tenant"),
    auth_mode="managed_identity",
)


def _build(_ctx: RunContext | None = None) -> EstateConnector:
    return EntraShadowAiConnector(MANIFEST)


DESCRIPTOR = ConnectorDescriptor(
    kind="entra_shadow_ai",
    display_name="Entra shadow AI discovery",
    mode="read",
    status="built",
    not_built_reason=None,
    verification_file="docs/connectors/verification/entra-shadow-ai.md",
    supported_clouds=("commercial", "government"),
    allowed_hosts=ALL_HOSTS,
    settings={
        "sign_ins_enabled": SettingSpec(
            key="sign_ins_enabled",
            type="boolean",
            description="Read sign-in logs (needs AuditLog.Read.All). On unless false.",
        ),
        "consent_enabled": SettingSpec(
            key="consent_enabled",
            type="boolean",
            description="Read delegated permission grants of the known apps (needs "
            "Directory.Read.All). On unless false.",
        ),
        "min_users_reported": SettingSpec(
            key="min_users_reported",
            type="integer",
            description="Smallest group reported as a number; smaller groups show only as "
            "'fewer than N' (default 5, floor 2).",
            min_value=2,
            max_value=1000,
        ),
        "known_apps_add": SettingSpec(
            key="known_apps_add",
            type="string",
            description="Customer additions to the known AI app list: comma-separated "
            "key=application id pairs (at most 20).",
            max_length=512,
        ),
        "known_apps_exclude": SettingSpec(
            key="known_apps_exclude",
            type="string",
            description="Known AI apps to ignore: comma-separated keys or application ids "
            "(at most 50).",
            max_length=512,
        ),
    },
    default_interval_seconds=6 * 3600,
    min_interval_seconds=3600,
    emits_events=False,
    credential_kinds=("managed_identity",),
    build=_build,
    conformance_factory=_build,
    token_scopes=ALL_TOKEN_SCOPES,
)
