"""Microsoft 365 Copilot estate connector (kind ``m365_copilot``, PRP-122). Read-only.

Built signals: usage and adoption aggregates (Graph v1.0 Copilot usage report) and interaction
audit metadata as counts (Office 365 Management Activity API, ``Audit.General``). Copilot Studio
agent inventory is not built: its documented API is delegated-user only. Commercial only. Verified
signals, permissions and availability: ``docs/connectors/verification/m365-copilot.md``.
"""

from __future__ import annotations

from neurosphere_connector import ConnectorDescriptor, EstateConnector, RunContext, SettingSpec
from neurosphere_connector.manifest import build_manifest
from neurosphere_contracts.connectors.v1.connector_manifest import Granularity

from neurosphere_connector_m365_copilot.connector import M365CopilotConnector
from neurosphere_connector_m365_copilot.hosts import ALL_HOSTS, ALL_TOKEN_SCOPES

__all__ = ["DESCRIPTOR", "MANIFEST", "M365CopilotConnector"]

MANIFEST = build_manifest(
    name="m365-copilot",
    version="1.0.0",
    capabilities=["usage_reports", "audit_events", "health_reporting"],
    supported_clouds=["commercial"],
    granularity=Granularity(time_grain="unknown", subject_level="tenant"),
    auth_mode="managed_identity",
)


def _build(_ctx: RunContext | None = None) -> EstateConnector:
    return M365CopilotConnector(MANIFEST)


DESCRIPTOR = ConnectorDescriptor(
    kind="m365_copilot",
    display_name="Microsoft 365 Copilot and Copilot Studio",
    mode="read",
    status="built",
    not_built_reason=None,
    verification_file="docs/connectors/verification/m365-copilot.md",
    supported_clouds=("commercial",),
    allowed_hosts=ALL_HOSTS,
    settings={
        "tenant_id": SettingSpec(
            key="tenant_id",
            type="string",
            required=True,
            description="Microsoft 365 tenant id (a GUID). It is the audit API path segment; "
            "tokens come from the managed identity.",
            max_length=36,
        ),
        "usage_period": SettingSpec(
            key="usage_period",
            type="string",
            description="Usage report period: D7, D28 (default), D90 or D180.",
            max_length=4,
        ),
        "usage_enabled": SettingSpec(
            key="usage_enabled",
            type="boolean",
            description="Read the usage report (needs Reports.Read.All). On unless false.",
        ),
        "audit_enabled": SettingSpec(
            key="audit_enabled",
            type="boolean",
            description="Read Copilot interaction counts from the audit feed (needs "
            "ActivityFeed.Read and a started Audit.General subscription). On unless false.",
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
