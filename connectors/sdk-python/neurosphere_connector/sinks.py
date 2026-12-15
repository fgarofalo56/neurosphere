"""Runner-provided output ports for estate connectors (PRP-117, clarifications 8 and 9).

A connector never holds a store client, a producer secret or a vendor user id. The runner builds
these ports (tenancy checked and audited) and hands them over in ``RunContext``. This module is a
protocol module: it imports no vendor SDK and no store code.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Protocol, runtime_checkable

from neurosphere_contracts.estate.v1.usage_report import UsageReport

from neurosphere_connector.vault import SecretValue

__all__ = [
    "EventSink",
    "InventorySink",
    "NoTokens",
    "Pseudonymizer",
    "TokenRefusedError",
    "TokenSource",
    "UsageSink",
]

Scalar = str | int | bool | None


@runtime_checkable
class Pseudonymizer(Protocol):
    """Maps a vendor user identifier to the catalog ``person_id`` form.

    The runner implements it as HMAC-SHA256 with a per-config salt held as a Key Vault reference.
    With no salt configured it raises (reason ``connector_salt_unavailable``); it never falls back
    to an unsalted or shared hash. Vendor user ids, UPNs and emails never leave the connector call.
    """

    def __call__(self, vendor_user_id: str) -> str: ...


@runtime_checkable
class UsageSink(Protocol):
    """Accepts aggregate usage reports (the generated ``UsageReport`` contract model)."""

    async def emit(self, report: UsageReport) -> None: ...


@runtime_checkable
class InventorySink(Protocol):
    """Create-only catalog discovery: never updates or deletes an existing entity."""

    async def create(
        self, *, entity_kind: str, natural_key: str, attributes: Mapping[str, Scalar]
    ) -> bool:
        """Create an entity; return False (and change nothing) when it already exists."""
        ...


@runtime_checkable
class EventSink(Protocol):
    """Accepts normalised telemetry events for connectors whose descriptor sets ``emits_events``."""

    async def emit(self, event: Mapping[str, object]) -> None: ...


class TokenRefusedError(Exception):
    """A token was refused before any credential object was built.

    ``reason`` is a stable machine code (``connector_credential_unavailable``,
    ``connector_scope_not_declared``); the message is the code only, never a scope or a token.
    """

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@runtime_checkable
class TokenSource(Protocol):
    """Mints a managed-identity access token for a scope the descriptor declares (clarification 19).

    The runner implements it. It returns a token only when the config's credential kind is
    ``managed_identity`` and ``scope`` is in ``ConnectorDescriptor.token_scopes``; otherwise it
    raises :class:`TokenRefusedError`. The token is a ``SecretValue``: it never appears in a log,
    a status document, an audit record or an exception.
    """

    async def get(self, scope: str) -> SecretValue: ...


class NoTokens:
    """The default ``RunContext.tokens``: every request is refused (nothing is configured)."""

    async def get(self, scope: str) -> SecretValue:
        raise TokenRefusedError("connector_credential_unavailable")
