"""Host, paths and URL builders (docs/connectors/verification/anthropic-claude.md).

The Claude API host only: no Azure Government availability is documented, and the cloud-platform
variants (Claude Platform on AWS, Claude Models on Google Cloud) use their own base URL and
credentials, which this connector does not build. Every URL and path literal in this package must
appear in the verification file (a test greps for it). Every path here is a GET; no write path is
named anywhere in the package.
"""

from __future__ import annotations

from typing import Final

__all__ = [
    "ALL_HOSTS",
    "API_HOST",
    "API_KEYS_PATH",
    "BASE_URL",
    "CLAUDE_CODE_PATH",
    "COMPLIANCE_ACTIVITIES_PATH",
    "COST_PATH",
    "USAGE_PATH",
    "WORKSPACES_PATH",
    "cloud_of",
    "url",
]

API_HOST: Final = "api.anthropic.com"
ALL_HOSTS: Final = (API_HOST,)
BASE_URL: Final = "https://api.anthropic.com"

USAGE_PATH: Final = "/v1/organizations/analytics/usage"
COST_PATH: Final = "/v1/organizations/analytics/cost"
CLAUDE_CODE_PATH: Final = "/v1/organizations/usage_report/claude_code"
WORKSPACES_PATH: Final = "/v1/organizations/workspaces"
API_KEYS_PATH: Final = "/v1/organizations/api_keys"
COMPLIANCE_ACTIVITIES_PATH: Final = "/v1/compliance/activities"

#: The only paths a request may name. ``url`` refuses anything else.
READ_PATHS: Final = frozenset(
    {
        USAGE_PATH,
        COST_PATH,
        CLAUDE_CODE_PATH,
        WORKSPACES_PATH,
        API_KEYS_PATH,
        COMPLIANCE_ACTIVITIES_PATH,
    }
)


def url(path: str) -> str:
    """The absolute URL of one allow-listed read path (ValueError for any other path)."""
    if path not in READ_PATHS:
        raise ValueError("path not allow-listed")
    return BASE_URL + path


def cloud_of(domain_id: str) -> str | None:
    """The cloud segment of a canonical domain id, or None when it is neither cloud."""
    head = domain_id.split(":", 1)[0]
    return head if head in ("commercial", "government") else None
