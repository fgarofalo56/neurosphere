"""Managed-identity token port of the connector runner (PRP-117, clarification 19).

``ManagedIdentityTokens`` implements the SDK's vendor-free ``TokenSource``. It mints a token only
when the config's credential kind is ``managed_identity`` AND the scope is one the descriptor
declares in ``token_scopes``; anything else raises ``TokenRefusedError`` with a reason code before
any credential object is built. The credential handling mirrors ``default_vault_token_provider``:
``DefaultAzureCredential`` with the cloud's login authority and the credential's
``managed_identity_client_id``. The blocking SDK call runs in a worker thread. The token is a
``SecretValue``; no log line, status document, audit record or exception carries a token, a scope
or the client id (every failure is the single reason ``connector_credential_unavailable``).
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import datetime
from typing import Any, Final, Protocol

from neurosphere_connector import ConnectorDescriptor, TokenRefusedError
from neurosphere_connector.vault import SecretValue
from neurosphere_contracts.admin.v1.connector_config import ConnectorConfig
from neurosphere_core.cloud import CloudName, profile_for

from neurosphere_workers.connector_runner.reasons import SCOPE_NOT_DECLARED, TOKEN_UNAVAILABLE

__all__ = ["CredentialFactory", "ManagedIdentityTokens", "default_credential_factory"]

#: A cached token is renewed this long before it expires.
_RENEW_BEFORE_SECONDS: Final = 120
#: A single token request is abandoned after this long.
_TOKEN_TIMEOUT_SECONDS: Final = 30.0


class _Credential(Protocol):
    def get_token(self, *scopes: str) -> Any: ...

    def close(self) -> None: ...


#: ``(authority, managed_identity_client_id) -> credential``. Called in a worker thread.
CredentialFactory = Callable[[str, str | None], _Credential]


def default_credential_factory(authority: str, client_id: str | None) -> _Credential:
    """``DefaultAzureCredential`` (workload identity) for the cloud authority."""
    from azure.identity import DefaultAzureCredential

    options: dict[str, Any] = {"authority": authority}
    if client_id is not None:
        options["managed_identity_client_id"] = client_id
    return DefaultAzureCredential(**options)  # type: ignore[no-any-return]


class ManagedIdentityTokens:
    """The ``RunContext.tokens`` of one run of one config."""

    def __init__(
        self,
        *,
        config: ConnectorConfig,
        descriptor: ConnectorDescriptor,
        cloud: CloudName,
        clock: Callable[[], datetime],
        credential_factory: CredentialFactory | None = None,
    ) -> None:
        credential = config.credential
        self._client_id = (
            credential.managed_identity_client_id
            if credential is not None and credential.kind == "managed_identity"
            else None
        )
        self._allowed = credential is not None and credential.kind == "managed_identity"
        self._scopes = frozenset(descriptor.token_scopes)
        self._cloud = cloud
        self._clock = clock
        self._factory = credential_factory or default_credential_factory
        self._cache: dict[str, tuple[SecretValue, float]] = {}

    def __repr__(self) -> str:
        return "ManagedIdentityTokens(...)"

    async def get(self, scope: str) -> SecretValue:
        if scope not in self._scopes:
            raise TokenRefusedError(SCOPE_NOT_DECLARED)
        if not self._allowed:
            raise TokenRefusedError(TOKEN_UNAVAILABLE)
        now = self._clock().timestamp()
        cached = self._cache.get(scope)
        if cached is not None and cached[1] - _RENEW_BEFORE_SECONDS > now:
            return cached[0]
        try:
            raw, expires_on = await asyncio.wait_for(
                asyncio.to_thread(self._mint, scope), _TOKEN_TIMEOUT_SECONDS
            )
        except Exception:
            # Every failure, including a timeout or an SDK error, is one code: no detail.
            raise TokenRefusedError(TOKEN_UNAVAILABLE) from None
        token = SecretValue(raw)
        self._cache[scope] = (token, expires_on)
        return token

    def _mint(self, scope: str) -> tuple[str, float]:
        credential = self._factory(profile_for(self._cloud).login_host, self._client_id)
        try:
            access = credential.get_token(scope)
            token, expires_on = access.token, float(access.expires_on)
        finally:
            credential.close()
        if not isinstance(token, str) or not token:
            raise ValueError("empty token")
        return token, expires_on
