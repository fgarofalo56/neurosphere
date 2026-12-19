"""Hosts, token scope and API version (docs/connectors/verification/purview.md).

Only the Commercial classic account endpoint is built. Azure Government has a documented account
host form (``{account}.purview.azure.us``) but its token audience was not found, so a Government
run is refused (``connector_cloud_unsupported``) and nothing here falls back to Commercial.

Microsoft Purview data governance is retiring: end of support 2027-11-12.
"""

from __future__ import annotations

import re
from typing import Final

__all__ = [
    "ACCOUNT_HOST_SUFFIX",
    "ALL_HOSTS",
    "ALL_TOKEN_SCOPES",
    "API_VERSION",
    "END_OF_SUPPORT",
    "TOKEN_SCOPE",
    "account_host",
    "cloud_of",
]

ACCOUNT_HOST_SUFFIX: Final = "purview.azure.com"
TOKEN_SCOPE: Final = "https://purview.azure.net/.default"  # noqa: S105 - an audience, not a secret
API_VERSION: Final = "2023-09-01"
END_OF_SUPPORT: Final = "2027-11-12"
#: ``allowed_hosts`` entries match the host itself or a DNS-label suffix, so one entry covers
#: every ``{account}.purview.azure.com``.
ALL_HOSTS: Final = (ACCOUNT_HOST_SUFFIX,)
ALL_TOKEN_SCOPES: Final = (TOKEN_SCOPE,)
_ACCOUNT: Final = re.compile(r"^[a-z0-9](?:[a-z0-9-]{1,61}[a-z0-9])$")


def account_host(account_name: object) -> str | None:
    """The data plane host of a validly named account, else ``None`` (never free text)."""
    if not isinstance(account_name, str) or not _ACCOUNT.fullmatch(account_name):
        return None
    return f"{account_name}.{ACCOUNT_HOST_SUFFIX}"


def cloud_of(domain_id: str) -> str | None:
    head = domain_id.split(":", 1)[0]
    return head if head in ("commercial", "government") else None
