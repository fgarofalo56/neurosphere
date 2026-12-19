"""Per-cloud Graph hosts, token scopes and URL builders.

Sources: docs/connectors/verification/entra-shadow-ai.md.

Graph service roots as PRP-118 verified them (https://learn.microsoft.com/graph/deployments
retrieved 2026-12-18). A Government run only ever builds Government URLs: nothing here falls back
to Commercial. Every URL literal in this package must appear in the verification file (a test
greps for it). Graph v1.0 only: no beta path is built.
"""

from __future__ import annotations

from datetime import datetime
from typing import Final, Literal

__all__ = [
    "ALL_HOSTS",
    "ALL_TOKEN_SCOPES",
    "CLOUD_HOSTS",
    "Cloud",
    "cloud_of",
    "grants_url",
    "graph_scope",
    "service_principal_url",
    "sign_ins_params",
    "sign_ins_url",
]

Cloud = Literal["commercial", "government"]

CLOUD_HOSTS: Final[dict[Cloud, str]] = {
    "commercial": "graph.microsoft.com",
    # US Gov L4 (GCC High). L5 (DoD) is not built (verification file).
    "government": "graph.microsoft.us",
}
ALL_HOSTS: Final = tuple(CLOUD_HOSTS.values())


def graph_scope(host: str) -> str:
    return f"https://{host}/.default"


ALL_TOKEN_SCOPES: Final = tuple(graph_scope(h) for h in ALL_HOSTS)


def _stamp(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def sign_ins_url(host: str) -> str:
    """``GET /v1.0/auditLogs/signIns`` (interactive and federated sign-ins)."""
    return f"https://{host}/v1.0/auditLogs/signIns"


def sign_ins_params(start: datetime, end: datetime) -> dict[str, str]:
    """The documented ``createdDateTime`` range filter (both bounds inclusive)."""
    return {"$filter": f"createdDateTime ge {_stamp(start)} and createdDateTime le {_stamp(end)}"}


def service_principal_url(host: str, app_id: str) -> str:
    """``GET /v1.0/servicePrincipals(appId='{appId}')`` (as PRP-118 verified it)."""
    return f"https://{host}/v1.0/servicePrincipals(appId='{app_id}')"


def grants_url(host: str, object_id: str) -> str:
    """``GET /v1.0/servicePrincipals/{id}/oauth2PermissionGrants`` (read only)."""
    return f"https://{host}/v1.0/servicePrincipals/{object_id}/oauth2PermissionGrants"


def cloud_of(domain_id: str) -> Cloud | None:
    """The cloud segment of a canonical domain id; None when it is neither cloud."""
    head = domain_id.split(":", 1)[0]
    if head == "commercial":
        return "commercial"
    if head == "government":
        return "government"
    return None
