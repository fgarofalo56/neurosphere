"""Target id and version of a Unity lineage push.

These live in core, not in the Unity connector, because the API draft route needs them. API
modules must never import the connector apply path; tests/security/actions/
test_single_executor_path.py enforces that.
"""

from __future__ import annotations

__all__ = ["lineage_target_id", "lineage_target_version"]


def lineage_target_id(cloud: str, customer_id: str, export_id: str) -> str:
    """``TargetRef.canonical_id`` of a Unity lineage push (``cloud:customer:unity_catalog:...``)."""
    return f"{cloud}:{customer_id}:unity_catalog:lineage_export:{export_id}"


def lineage_target_version(digest: str) -> str:
    return f"lineage-export-{digest[:32]}"
