"""Hosts, token scope and setting validation (docs/connectors/verification/unity-catalog.md).

Only Azure Commercial workspaces (``adb-<id>.<n>.azuredatabricks.net``) are built. Azure
Government Databricks regions do not support Unity Catalog (the new Government environment is
Beta, opt-in, no CUI), so a Government run is refused and nothing falls back to Commercial.
"""

from __future__ import annotations

import re
from typing import Final

__all__ = [
    "ALL_HOSTS",
    "ALL_TOKEN_SCOPES",
    "AZURE_DATABRICKS_RESOURCE",
    "COMMERCIAL_SUFFIX",
    "GOVERNMENT_UNSUPPORTED",
    "TOKEN_SCOPE",
    "cloud_of",
    "warehouse_id",
    "workspace_host",
]

COMMERCIAL_SUFFIX: Final = "azuredatabricks.net"
#: The Azure Databricks resource (Entra application) a workload token is issued for.
AZURE_DATABRICKS_RESOURCE: Final = "2ff814a6-3304-4ab8-85cb-cd0e6f879c1d"
TOKEN_SCOPE: Final = f"{AZURE_DATABRICKS_RESOURCE}/.default"
#: ``allowed_hosts`` entries match the host itself or a DNS-label suffix.
ALL_HOSTS: Final = (COMMERCIAL_SUFFIX,)
ALL_TOKEN_SCOPES: Final = (TOKEN_SCOPE,)
GOVERNMENT_UNSUPPORTED: Final = "unity_catalog_not_supported_in_government"
_LABEL: Final = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
_WAREHOUSE: Final = re.compile(r"^[A-Za-z0-9]{1,64}$")
_SUFFIX_LABELS: Final = COMMERCIAL_SUFFIX.split(".")


def workspace_host(value: object) -> str | None:
    """A Commercial workspace host (no scheme, port or path), else ``None`` (never free text).

    The suffix is compared by whole DNS labels, never by substring, so
    ``evil-azuredatabricks.net`` or ``azuredatabricks.net.evil.example`` is refused.
    """
    if not isinstance(value, str) or len(value) > 253:
        return None
    labels = value.split(".")
    if len(labels) <= len(_SUFFIX_LABELS) or labels[-len(_SUFFIX_LABELS) :] != _SUFFIX_LABELS:
        return None
    if not all(_LABEL.fullmatch(label) for label in labels):
        return None
    return value


def warehouse_id(value: object) -> str | None:
    """The SQL warehouse id (the letters and digits after ``/sql/1.0/warehouses/``)."""
    if not isinstance(value, str) or not _WAREHOUSE.fullmatch(value):
        return None
    return value


def cloud_of(domain_id: str) -> str | None:
    head = domain_id.split(":", 1)[0]
    return head if head in ("commercial", "government") else None
