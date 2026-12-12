"""Token provider port: bearer tokens for outbound calls, independent of the identity vendor."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, SecretStr

__all__ = ["AccessToken", "TokenProvider"]


class AccessToken(BaseModel):
    model_config = ConfigDict(frozen=True)

    token: SecretStr
    expires_on: int
    """Expiry as epoch seconds (UTC)."""


@runtime_checkable
class TokenProvider(Protocol):
    async def get_token(self, *scopes: str) -> AccessToken: ...

    async def close(self) -> None: ...
