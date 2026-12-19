"""Hosts and URL builders (docs/connectors/verification/github-copilot.md).

GitHub.com only: no Government route and no GitHub Enterprise Server or GHE.com host is verified,
so nothing here builds one. Every URL literal in this package must appear in the verification file
(a test greps for it).
"""

from __future__ import annotations

import re
from typing import Final
from urllib.parse import urlsplit

__all__ = [
    "ALL_HOSTS",
    "API_HOST",
    "DOWNLOAD_DOMAIN",
    "cloud_of",
    "download_link_ok",
    "org_of",
    "seats_url",
    "usage_url",
]

API_HOST: Final = "api.github.com"
DOWNLOAD_DOMAIN: Final = "githubusercontent.com"
ALL_HOSTS: Final = (API_HOST, DOWNLOAD_DOMAIN)
_API_ROOT: Final = "https://api.github.com/orgs/"
# A GitHub organization login: alphanumerics and single hyphens, at most 39 characters.
_ORG: Final = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}$")


def org_of(raw: object) -> str | None:
    """The organization login when it is well formed (it becomes a URL path segment)."""
    return raw if isinstance(raw, str) and _ORG.fullmatch(raw) else None


def seats_url(org: str, page: int) -> str:
    return f"{_API_ROOT}{org}/copilot/billing/seats?per_page=100&page={page}"


def usage_url(org: str) -> str:
    return f"{_API_ROOT}{org}/copilot/metrics/reports/organization-28-day/latest"


def download_link_ok(url: str) -> bool:
    """True for an https link on githubusercontent.com or a subdomain, with no port or login."""
    try:
        parts = urlsplit(url)
        host, port = parts.hostname, parts.port
    except ValueError:
        return False
    return (
        parts.scheme == "https"
        and port is None
        and parts.username is None
        and parts.password is None
        and host is not None
        and (host == DOWNLOAD_DOMAIN or host.endswith("." + DOWNLOAD_DOMAIN))
    )


def cloud_of(domain_id: str) -> str | None:
    """The cloud segment of a canonical domain id, or None when it is neither cloud."""
    head = domain_id.split(":", 1)[0]
    return head if head in ("commercial", "government") else None
