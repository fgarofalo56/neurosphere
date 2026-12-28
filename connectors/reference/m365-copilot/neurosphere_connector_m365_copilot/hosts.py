"""Hosts, token scopes and URL builders (docs/connectors/verification/m365-copilot.md).

Commercial only: the Graph v1.0 usage report is not available in any Government cloud and the
Government audit routes are unverified (OPEN), so nothing here ever builds a Government URL.
Every URL literal in this package must appear in the verification file (a test greps for it).
"""

from __future__ import annotations

import re
from typing import Final

__all__ = [
    "ALL_HOSTS",
    "ALL_TOKEN_SCOPES",
    "GRAPH_HOST",
    "GRAPH_SCOPE",
    "MANAGE_HOST",
    "MANAGE_SCOPE",
    "USAGE_PERIODS",
    "audit_content_path",
    "audit_list_url",
    "cloud_of",
    "tenant_id_of",
    "usage_url",
]

GRAPH_HOST: Final = "graph.microsoft.com"
MANAGE_HOST: Final = "manage.office.com"
ALL_HOSTS: Final = (GRAPH_HOST, MANAGE_HOST)
GRAPH_SCOPE: Final = "https://graph.microsoft.com/.default"
MANAGE_SCOPE: Final = "https://manage.office.com/.default"
ALL_TOKEN_SCOPES: Final = (GRAPH_SCOPE, MANAGE_SCOPE)

#: Values documented for the v1.0 path that the connector requests (``ALL`` is not requested;
#: ``D30`` belongs to the beta path, which is never used).
USAGE_PERIODS: Final = {"D7": 7, "D28": 28, "D90": 90, "D180": 180}
_USAGE_BASE: Final = "https://graph.microsoft.com/v1.0/copilot/reports/"
_MANAGE_ROOT: Final = "https://manage.office.com/api/v1.0/"
_TENANT: Final = re.compile(r"^[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}$")


def usage_url(period: str) -> str:
    """Graph v1.0 usage report for one documented period (``version`` is left at its default).

    The period is a string parameter, so it is sent in single quotes (unquoted it is refused with
    400). Only a value in :data:`USAGE_PERIODS` is ever placed in the URL.
    """
    if period not in USAGE_PERIODS:
        raise ValueError("unsupported usage period")
    return f"{_USAGE_BASE}getMicrosoft365CopilotUsageUserDetail(period='{period}')"


def tenant_id_of(raw: object) -> str | None:
    """The tenant id when it is a GUID (it becomes a URL path segment), else None."""
    return raw.lower() if isinstance(raw, str) and _TENANT.fullmatch(raw) else None


def audit_content_path(tenant_id: str) -> str:
    """Path prefix every audit blob URL must start with (a blob outside it is never fetched)."""
    return f"/api/v1.0/{tenant_id}/activity/feed/"


def audit_list_url(tenant_id: str, start: str, end: str) -> str:
    """List ``Audit.General`` content for one availability window (start inclusive)."""
    return (
        f"{_MANAGE_ROOT}{tenant_id}/activity/feed/subscriptions/content"
        f"?contentType=Audit.General&startTime={start}&endTime={end}"
        f"&PublisherIdentifier={tenant_id}"
    )


def cloud_of(domain_id: str) -> str | None:
    """The cloud segment of a canonical domain id, or None when it is neither cloud."""
    head = domain_id.split(":", 1)[0]
    return head if head in ("commercial", "government") else None
