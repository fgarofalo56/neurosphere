"""Shared HTTP plumbing for the REST adapters: token, SSE framing, error translation.

Credentials are managed identity (or any caller-supplied :class:`TokenSource`) only; this
module never accepts, stores or logs a raw key. Redirects are never followed, so a bearer
token cannot be replayed at another host. Error details carry the status code only.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Final, Protocol

import httpx
from pydantic import SecretStr

from neurosphere_core.errors import (
    DependencyTransientError,
    ForbiddenError,
    NeuroSphereError,
    RateLimitedError,
    UnauthorizedError,
)

REQUEST_TIMEOUT: Final = httpx.Timeout(connect=10.0, read=60.0, write=30.0, pool=10.0)
_DEFAULT_RETRY_AFTER: Final = 5


class TokenValue(Protocol):
    """A token result: ``token`` is a ``SecretStr`` (the port) or a plain ``str`` (Azure shape)."""

    @property
    def token(self) -> str | SecretStr: ...


class TokenSource(Protocol):
    """What the adapters need to get a bearer token, in either of two shapes.

    ``neurosphere_core.platform.ports.TokenProvider`` (``get_token`` returns an ``AccessToken``
    whose ``token`` is a ``SecretStr``) and the Azure ``AsyncTokenCredential`` shape (``token`` is
    a ``str``) both satisfy it, so this module imports no cloud SDK.
    """

    async def get_token(self, *scopes: str) -> TokenValue: ...


def _token_text(value: str | SecretStr) -> str:
    return value.get_secret_value() if isinstance(value, SecretStr) else value


async def provider_headers(
    credential: TokenSource, *scopes: str, accept: str = "text/event-stream"
) -> dict[str, str]:
    """Authorization headers with no vendor-specific header (never logged)."""
    try:
        token = await credential.get_token(*scopes)
    except Exception as exc:
        raise DependencyTransientError(
            "model endpoint token acquisition failed", reason="token_unavailable"
        ) from exc
    return {
        "Authorization": f"Bearer {_token_text(token.token)}",
        "Content-Type": "application/json",
        "Accept": accept,
    }


async def bearer_headers(
    credential: TokenSource, scope: str, correlation_id: str
) -> dict[str, str]:
    """``provider_headers`` plus the Azure request-correlation header."""
    headers = await provider_headers(credential, scope)
    return {**headers, "x-ms-client-request-id": correlation_id}


def error_for_status(response: httpx.Response) -> NeuroSphereError:
    """Translate a non-2xx model response into the taxonomy without echoing its body."""
    status = response.status_code
    if status == 401:
        return UnauthorizedError("model endpoint rejected the identity", reason="model_auth")
    if status == 403:
        return ForbiddenError("model endpoint denied access", reason="model_auth")
    if status == 429:
        raw = response.headers.get("retry-after", "")
        retry = int(raw) if raw.isdigit() else _DEFAULT_RETRY_AFTER
        return RateLimitedError(retry, "model endpoint is rate limiting", reason="model_throttled")
    if status >= 500:
        return DependencyTransientError(
            f"model endpoint unavailable (HTTP {status})", reason="model_unavailable"
        )
    return DependencyTransientError(
        f"model endpoint rejected the request (HTTP {status})",
        reason="model_request_rejected",
        upstream_invalid=True,
    )


async def sse_data(response: httpx.Response) -> AsyncIterator[str]:
    """Yield the payload of each ``data:`` line of a server-sent-event stream."""
    async for line in response.aiter_lines():
        if line.startswith("data:"):
            yield line[5:].strip()
