"""Microsoft Purview estate connector (kind ``purview``, PRP-120). Thin, read-only, retiring.

Microsoft Purview data governance (Data Map, Unified Catalog) is retiring: no new accounts can be
created and support ends 2027-11-12 (owner scope decision 2026-12-18). This connector reads
classifications, Data Map asset labels and lineage from an EXISTING account's Data Map data plane
and feeds the cloud-neutral label model. Verified signals, role and cloud availability:
``docs/connectors/verification/purview.md``.
"""

from __future__ import annotations

from neurosphere_connector import ConnectorDescriptor, EstateConnector, RunContext, SettingSpec
from neurosphere_connector.manifest import build_manifest
from neurosphere_contracts.connectors.v1.connector_manifest import Granularity

from neurosphere_connector_purview.connector import PurviewConnector
from neurosphere_connector_purview.hosts import ALL_HOSTS, ALL_TOKEN_SCOPES, END_OF_SUPPORT

__all__ = ["DESCRIPTOR", "END_OF_SUPPORT", "MANIFEST", "PurviewConnector"]

MANIFEST = build_manifest(
    name="purview",
    version="1.0.0",
    capabilities=["catalog_discovery"],
    supported_clouds=["commercial"],
    granularity=Granularity(time_grain="unknown", subject_level="unknown"),
    auth_mode="managed_identity",
)


def _build(_ctx: RunContext | None = None) -> EstateConnector:
    return PurviewConnector(MANIFEST)


DESCRIPTOR = ConnectorDescriptor(
    kind="purview",
    display_name="Microsoft Purview (retiring, end of support 2027-11-12)",
    mode="read",
    status="built",
    not_built_reason=None,
    verification_file="docs/connectors/verification/purview.md",
    supported_clouds=("commercial",),
    allowed_hosts=ALL_HOSTS,
    settings={
        "account_name": SettingSpec(
            key="account_name",
            type="string",
            description="Name of the existing Purview account (the host is "
            "{account_name}.purview.azure.com). Needs the Data Reader collection role only.",
            max_length=63,
        ),
        "collections": SettingSpec(
            key="collections",
            type="string",
            description="Comma-separated collection names to read (at most 8). Empty: the whole "
            "account the role can see.",
            max_length=512,
        ),
        "read_lineage": SettingSpec(
            key="read_lineage",
            type="boolean",
            description="Read lineage around matched assets and record inferred depends_on edges.",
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
