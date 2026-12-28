"""The Azure default token source of the Databricks executor (moved by PRP-95)."""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from azure.identity.aio import DefaultAzureCredential

__all__ = ["databricks_token_source"]


def databricks_token_source(
    scope: str, authority: str | None = None
) -> tuple[Callable[[], Awaitable[str]], Callable[[], Awaitable[None]]]:
    """``(token, close)`` over ``DefaultAzureCredential``; nothing is requested until ``token``."""
    credential = (
        DefaultAzureCredential(authority=authority) if authority else DefaultAzureCredential()
    )

    async def token() -> str:
        return (await credential.get_token(scope)).token

    return token, credential.close
