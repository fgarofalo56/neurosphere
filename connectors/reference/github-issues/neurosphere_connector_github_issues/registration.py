"""Register the GitHub Issues write target (PRP-133 item 5).

Called by ``neurosphere_workers.runtime.factories.register_write_targets``, which both the
executor worker and the API run, so the API dry-runs against exactly the connector the worker
applies with. ``NS_TICKETS_GITHUB_ENABLED`` off (the default) registers nothing and
``ticket_create`` stays advisory. An enabled configuration that cannot be used is skipped with a
logged reason code (never a setting value): Government deployment, unknown host, missing
repository or credential reference.

The credential is the Key Vault reference in ``NS_TICKETS_GITHUB_CREDENTIAL_URI``, read by the
injected ``secret_reader`` (the worker's managed-identity Key Vault reader) at call time through a
``CredentialBroker``. Without a reader every call that needs the token is refused
``credential_resolution_failed``; the API registers it that way because it only dry-runs, and a
dry run never needs the token.
"""

from __future__ import annotations

import logging
from typing import Any, Final, Protocol

import httpx
from neurosphere_connector.vault import CredentialBroker, SecretValue
from neurosphere_connector.write import WriteTargetRegistry
from neurosphere_contracts.admin.v1.credential_reference import CredentialReference
from neurosphere_contracts.connectors.v1.connector_manifest import CredentialRef
from neurosphere_core.incidents.ticketing import GITHUB_ISSUES_CONNECTOR
from neurosphere_core.incidents.ticketing.settings import (
    CREDENTIAL_NAME,
    GitHubTarget,
    TicketsGithubSettings,
    load_tickets_settings,
    resolve_target,
)

from neurosphere_connector_github_issues.client import GitHubIssuesClient
from neurosphere_connector_github_issues.connector import GitHubIssuesConnector, TicketRecords

__all__ = ["SecretReader", "build_github_issues_connector", "build_ticket_targets"]

_log = logging.getLogger("neurosphere_connector_github_issues")
_NO_READER: Final = "credential_reader_unavailable"


class SecretReader(Protocol):
    """The worker's Key Vault reader shape: ``read(reference) -> SecretStr``."""

    async def read(self, reference: CredentialReference) -> Any: ...


class _ReaderResolver:
    def __init__(self, reader: SecretReader | None) -> None:
        self._reader = reader

    async def resolve(self, ref: CredentialRef) -> SecretValue:
        if self._reader is None:
            raise LookupError(_NO_READER)
        secret = await self._reader.read(
            CredentialReference(kind="key_vault_secret", secret_uri=ref.vault_ref)
        )
        return SecretValue(secret.get_secret_value())


def _skipped(reason: str) -> None:
    _log.warning(
        "write target not registered: github_issues (%s)",
        reason,
        extra={"event": "write_target.skipped", "target": "github_issues", "reason": reason},
    )


def build_github_issues_connector(
    target: GitHubTarget,
    *,
    secret_reader: SecretReader | None,
    transport: httpx.AsyncBaseTransport | None = None,
    records: TicketRecords | None = None,
) -> GitHubIssuesConnector:
    broker = CredentialBroker(_ReaderResolver(secret_reader), [target.credential])

    async def bearer() -> str:
        return (await broker.get(CREDENTIAL_NAME)).reveal()

    async def rejected() -> None:
        await broker.notify_rotated(CREDENTIAL_NAME)

    client = GitHubIssuesClient(
        base_url=target.base_url,
        repository=target.repository,
        token=bearer,
        on_rejected=rejected,
        transport=transport,
    )
    return GitHubIssuesConnector(target, client, records=records)


def build_ticket_targets(
    registry: WriteTargetRegistry,
    *,
    cloud: str,
    settings: TicketsGithubSettings | None = None,
    secret_reader: SecretReader | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    records: TicketRecords | None = None,
) -> tuple[str, ...]:
    """Register ``github-issues`` when configured; returns the names registered."""
    try:
        config = settings if settings is not None else load_tickets_settings()
    except ValueError as exc:
        _skipped(str(exc))
        return ()
    if not config.enabled:
        return ()
    target = resolve_target(config, cloud=cloud)
    if isinstance(target, str):
        _skipped(target)
        return ()
    if registry.holds(GITHUB_ISSUES_CONNECTOR):
        _skipped("write_target_duplicate")
        return ()
    registry.register(
        build_github_issues_connector(
            target, secret_reader=secret_reader, transport=transport, records=records
        )
    )
    _log.info(
        "write target registered: %s",
        GITHUB_ISSUES_CONNECTOR,
        extra={
            "event": "write_target.registered",
            "target": "github_issues",
            "connector": GITHUB_ISSUES_CONNECTOR,
        },
    )
    return (GITHUB_ISSUES_CONNECTOR,)
