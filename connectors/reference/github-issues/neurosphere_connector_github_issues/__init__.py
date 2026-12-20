"""GitHub Issues write connector for ``ticket_create`` (PRP-133).

Built per docs/connectors/verification/github-issues.md: create, read back by number, close with
a comment on undo, never delete. Write connectors are reached through the action executor only;
the connector runner never schedules this descriptor (it exists for status and coverage).
"""

from __future__ import annotations

from typing import Final

import httpx
from neurosphere_connector import ConnectorDescriptor
from neurosphere_contracts.connectors.v1.connector_manifest import CredentialRef
from neurosphere_core.incidents.ticketing.settings import (
    CREDENTIAL_NAME,
    GITHUB_API_HOST,
    GitHubTarget,
    TicketsGithubSettings,
    load_tickets_settings,
    resolve_target,
)

from neurosphere_connector_github_issues.connector import (
    DOCUMENTATION_URL,
    REPOSITORY_NOT_ALLOWED,
    GitHubIssuesConnector,
    InMemoryTicketRecords,
    TicketRecords,
    github_issues_manifest,
)
from neurosphere_connector_github_issues.registration import (
    build_github_issues_connector,
    build_ticket_targets,
)

__all__ = [
    "CREDENTIAL_NAME",
    "DESCRIPTOR",
    "DOCUMENTATION_URL",
    "GITHUB_API_HOST",
    "REPOSITORY_NOT_ALLOWED",
    "GitHubIssuesConnector",
    "GitHubTarget",
    "InMemoryTicketRecords",
    "TicketRecords",
    "TicketsGithubSettings",
    "build_github_issues_connector",
    "build_ticket_targets",
    "github_issues_manifest",
    "load_tickets_settings",
    "resolve_target",
]

#: Placeholder target for the conformance kit: no network, no real vault.
_CONFORMANCE_TARGET: Final = GitHubTarget(
    host=GITHUB_API_HOST,
    base_url=f"https://{GITHUB_API_HOST}",
    repository="example-org/ns-tickets",
    credential=CredentialRef(
        name=CREDENTIAL_NAME,
        vault_ref="https://example-vault.vault.azure.net/secrets/github-issues-placeholder",
    ),
)


def _offline(request: httpx.Request) -> httpx.Response:
    return httpx.Response(503)


def _conformance() -> GitHubIssuesConnector:
    return build_github_issues_connector(
        _CONFORMANCE_TARGET, secret_reader=None, transport=httpx.MockTransport(_offline)
    )


DESCRIPTOR: ConnectorDescriptor = ConnectorDescriptor(
    kind="github_issues",
    display_name="GitHub Issues (ticketing)",
    mode="write",
    status="built",
    not_built_reason=None,
    verification_file="docs/connectors/verification/github-issues.md",
    supported_clouds=("commercial",),
    allowed_hosts=(GITHUB_API_HOST,),
    settings={},
    default_interval_seconds=3600,
    min_interval_seconds=300,
    emits_events=False,
    credential_kinds=("key_vault_secret",),
    build=None,
    conformance_factory=_conformance,
)
