"""Databricks Unity Catalog estate connector (kind ``unity_catalog``, PRP-121). Read-only.

Reads table and column tags, governed tag keys and (optionally) table lineage of the configured
catalogs through fixed SELECT statements on a SQL warehouse and feeds the cloud-neutral label
model (``system: unity_catalog``). Azure Commercial only: Azure Databricks Government regions do
not support Unity Catalog. Verified signals, privileges and availability:
``docs/connectors/verification/unity-catalog.md``.

``UnityLineagePushConnector`` (``lineage_push.py``) is the lineage push-back write connector; it
is never part of the read path and is registered by the worker only behind a verified transport.
"""

from __future__ import annotations

from neurosphere_connector import ConnectorDescriptor, EstateConnector, RunContext, SettingSpec
from neurosphere_connector.manifest import build_manifest
from neurosphere_contracts.connectors.v1.connector_manifest import Granularity

from neurosphere_connector_unity_catalog.connector import UnityCatalogConnector
from neurosphere_connector_unity_catalog.hosts import ALL_HOSTS, ALL_TOKEN_SCOPES

__all__ = ["DESCRIPTOR", "MANIFEST", "UnityCatalogConnector"]

MANIFEST = build_manifest(
    name="unity_catalog",
    version="1.0.0",
    capabilities=["catalog_discovery"],
    supported_clouds=["commercial"],
    granularity=Granularity(time_grain="unknown", subject_level="unknown"),
    auth_mode="managed_identity",
)


def _build(_ctx: RunContext | None = None) -> EstateConnector:
    return UnityCatalogConnector(MANIFEST)


DESCRIPTOR = ConnectorDescriptor(
    kind="unity_catalog",
    display_name="Databricks Unity Catalog",
    mode="read",
    status="built",
    not_built_reason=None,
    verification_file="docs/connectors/verification/unity-catalog.md",
    supported_clouds=("commercial",),
    allowed_hosts=ALL_HOSTS,
    settings={
        "workspace_host": SettingSpec(
            key="workspace_host",
            type="string",
            required=True,
            description="Workspace host, for example adb-1234567890123456.7.azuredatabricks.net "
            "(no scheme or path). Commercial only.",
            max_length=253,
        ),
        "warehouse_id": SettingSpec(
            key="warehouse_id",
            type="string",
            required=True,
            description="SQL warehouse id (after /sql/1.0/warehouses/ in its HTTP path). The "
            "identity needs permission to use it.",
            max_length=64,
        ),
        "catalogs": SettingSpec(
            key="catalogs",
            type="string",
            required=True,
            description="Comma-separated catalog names to read (1 to 8). The identity needs "
            "BROWSE on each.",
            max_length=512,
        ),
        "read_lineage": SettingSpec(
            key="read_lineage",
            type="boolean",
            description="Read table lineage (last 30 days) between matched tables and record "
            "inferred depends_on edges.",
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
