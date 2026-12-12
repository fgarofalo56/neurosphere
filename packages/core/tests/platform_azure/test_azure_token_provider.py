"""PRP-87 item 3: ``AzureTokenProvider`` implements the ``TokenProvider`` port over a credential."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

from neurosphere_core.platform.azure import AzureTokenProvider
from neurosphere_core.platform.ports import AccessToken, TokenProvider


class FakeCredential:
    def __init__(self) -> None:
        self.scopes: tuple[str, ...] = ()
        self.closed = False

    async def get_token(self, *scopes: str, **_kwargs: Any) -> Any:
        self.scopes = scopes
        return SimpleNamespace(token="fake-token-value", expires_on=1_900_000_000.9)  # noqa: S106

    async def close(self) -> None:
        self.closed = True


def test_provider_satisfies_the_token_provider_port() -> None:
    provider = AzureTokenProvider(FakeCredential())  # type: ignore[arg-type]
    assert isinstance(provider, TokenProvider)


def test_get_token_wraps_the_credential_token() -> None:
    credential = FakeCredential()
    provider = AzureTokenProvider(credential)  # type: ignore[arg-type]
    token = asyncio.run(provider.get_token("scope-a", "scope-b"))
    assert isinstance(token, AccessToken)
    assert credential.scopes == ("scope-a", "scope-b")
    assert token.token.get_secret_value() == "fake-token-value"
    assert token.expires_on == 1_900_000_000
    assert "fake-token-value" not in repr(token)


def test_close_closes_the_wrapped_credential() -> None:
    credential = FakeCredential()
    asyncio.run(AzureTokenProvider(credential).close())  # type: ignore[arg-type]
    assert credential.closed is True


def test_close_tolerates_a_credential_without_close() -> None:
    class NoClose:
        async def get_token(self, *scopes: str, **_kwargs: Any) -> Any:
            return SimpleNamespace(token="t", expires_on=1)  # noqa: S106

    asyncio.run(AzureTokenProvider(NoClose()).close())  # type: ignore[arg-type]
