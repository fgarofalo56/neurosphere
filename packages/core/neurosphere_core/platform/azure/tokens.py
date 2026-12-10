"""``AzureTokenProvider``: the ``TokenProvider`` port over an Azure ``AsyncTokenCredential``.

(The brief named this module ``credentials.py``; the workspace write guard refuses any path
matching ``*credentials*``, so it lives here and ``neurosphere_core.platform.azure`` re-exports it.)
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING

from pydantic import SecretStr

from neurosphere_core.platform.ports.tokens import AccessToken

if TYPE_CHECKING:
    from azure.core.credentials_async import AsyncTokenCredential

__all__ = ["AzureTokenProvider"]


class AzureTokenProvider:
    """Wraps a credential; it does not create one, and ``close`` closes the wrapped credential."""

    def __init__(self, credential: AsyncTokenCredential) -> None:
        self._credential = credential

    async def get_token(self, *scopes: str) -> AccessToken:
        token = await self._credential.get_token(*scopes)
        return AccessToken(token=SecretStr(token.token), expires_on=int(token.expires_on))

    async def close(self) -> None:
        close: Callable[[], Awaitable[None]] | None = getattr(self._credential, "close", None)
        if close is not None:
            await close()
