"""The four composition profiles of PRP-87 Clarification 2 (all ``NS_ENV=local``).

Overrides are refused outside local, and the snapshot needs the fake Cosmos factory, so every
profile composes under ``NS_ENV=local``. ``full`` switches on every optional component that the
process environment alone can enable. Not reachable from the environment, so recorded as
``disabled`` in every profile: interaction capture and the explorer (a stored setting, PRP-99),
and the agent matcher's optional inputs.
"""

from __future__ import annotations

from collections.abc import Mapping

from .recorder import Profile

__all__ = ["PROFILES"]

_COPILOT_ENDPOINTS: Mapping[str, str] = {
    "commercial": "https://ns-snapshot.openai.azure.com",
    "government": "https://ns-snapshot.openai.azure.us",
}
_COPILOT_FEATURES: Mapping[str, str] = {
    "commercial": "model_gpt_4_1_mini",
    "government": "model_gpt_4o",
}
_COPILOT_SKUS: Mapping[str, str] = {
    "commercial": "Global Standard",
    "government": "Data Zone Standard",
}
_DATABRICKS_HOSTS: Mapping[str, str] = {
    "commercial": "adb-1234567890123456.7.azuredatabricks.net",
    "government": "adb-1234567890123456.7.databricks.azure.us",
}
_REGIONS: Mapping[str, str] = {"commercial": "eastus2", "government": "usgovvirginia"}
_SEARCH_REGIONS: Mapping[str, str] = {"commercial": "eastus", "government": "usgovvirginia"}


def _full_env(cloud: str) -> dict[str, str]:
    """Every optional component the environment alone can switch on."""
    region = _REGIONS[cloud]
    return {
        "NS_COSMOS_KEY": "snapshot-placeholder",  # the sync price-store client wants one
        "NS_INGEST_PRODUCER_STORE": "true",
        "NS_SCAN_ENABLED": "true",
        "NS_DEPLOY_APPLY_ENABLED": "true",
        "NS_DEPLOY_APPLY_REGISTER_CONTAINER": "deploy_register",
        "NS_AUDIT_SIEM_SINK": "eventhubs",
        "NS_AUDIT_SIEM_EVENTHUBS_NAME": "siem",
        "NS_COPILOT_MODE": "approved_endpoint",
        "NS_COPILOT_ENDPOINT": _COPILOT_ENDPOINTS[cloud],
        "NS_COPILOT_DEPLOYMENT": "gpt-4o",
        "NS_COPILOT_REGION": region,
        "NS_COPILOT_MODEL_FEATURE": _COPILOT_FEATURES[cloud],
        "NS_COPILOT_SKU": _COPILOT_SKUS[cloud],
        "NS_MCP_RESOURCE_SERVER_URL": "https://ns-snapshot.example.test/mcp",
        "NS_MCP_AUDIENCES": '["api://ns-snapshot-mcp"]',
        "NS_SEARCH_PROVIDER": "azure",
        "NS_SEARCH_SERVICE": "ns-snapshot-search",
        "NS_SEARCH_REGION": _SEARCH_REGIONS[cloud],
        "NS_ANALYTICS_BACKEND": "databricks",
        "NS_ANALYTICS_REGION": region,
        "NS_ANALYTICS_DATABRICKS_HOST": _DATABRICKS_HOSTS[cloud],
        "NS_ANALYTICS_DATABRICKS_WAREHOUSE_ID": "0123456789abcdef",
        "NS_ANALYTICS_DATABRICKS_CATALOG": "main",
        "NS_ANALYTICS_DATABRICKS_SCHEMA": "ns",
    }


FIXTURE_ENV: Mapping[str, str] = {
    "NS_SEARCH_PROVIDER": "fixture",
    "NS_COPILOT_MODE": "recorded",
    "NS_ANALYTICS_BACKEND": "fixture",
}

PROFILES: tuple[Profile, ...] = (
    Profile("commercial", "commercial", _full_env("commercial"), blob=True),
    Profile("government", "government", _full_env("government"), blob=True),
    Profile("commercial_fixture", "commercial", FIXTURE_ENV),
    Profile("commercial_minimal", "commercial"),
    # Addition to the four of Clarification 2: the same Commercial composition, but with the
    # Cosmos client built by compose_app through create_cosmos_client (the path item 3 moves).
    Profile(
        "commercial_cosmos_from_settings",
        "commercial",
        _full_env("commercial"),
        blob=True,
        cosmos_from_settings=True,
    ),
)
