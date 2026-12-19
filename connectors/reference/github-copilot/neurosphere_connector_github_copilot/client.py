"""Bounded, reason-coded GETs over the runner's egress-guarded client.

A response becomes bytes or a reason code; a body is never logged, kept past the call or raised.
A 429, or a 403 that carries ``Retry-After``, raises ``RateLimitedError`` so the run stops and the
runner backs off: nothing is retried here. Error bodies are never read into any output.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

import httpx
from neurosphere_connector.vault import SecretValue
from neurosphere_core.errors import RateLimitedError

__all__ = [
    "CREDENTIAL_REJECTED",
    "MAX_BODY_BYTES",
    "NOT_FOUND",
    "NO_CONTENT",
    "TOO_LARGE",
    "VENDOR_ERROR",
    "Budget",
    "BudgetExhaustedError",
    "Reply",
    "get",
]

CREDENTIAL_REJECTED: Final = "credential_rejected"
NOT_FOUND: Final = "github_not_found"
VENDOR_ERROR: Final = "github_vendor_error"
TOO_LARGE: Final = "github_response_too_large"
NO_CONTENT: Final = "no_content"
MAX_BODY_BYTES: Final = 8 * 1024 * 1024
_API_VERSION: Final = "2022-11-28"


class BudgetExhaustedError(Exception):
    """The per-run request budget is spent. Fixed message."""

    def __init__(self) -> None:
        super().__init__("request budget exhausted")


@dataclass(slots=True)
class Budget:
    remaining: int

    def spend(self) -> None:
        if self.remaining <= 0:
            raise BudgetExhaustedError
        self.remaining -= 1


@dataclass(slots=True)
class Reply:
    content: bytes = b""
    reason: str | None = None

    @property
    def ok(self) -> bool:
        return self.reason is None


def _retry_after(response: httpx.Response) -> int | None:
    """Whole seconds from a numeric Retry-After, bounded to an hour; None when absent."""
    raw = response.headers.get("Retry-After", "")
    return min(int(raw), 3600) if raw.isdigit() else None


def _reason(response: httpx.Response) -> str:
    status = response.status_code
    if status in (401, 403):
        return CREDENTIAL_REJECTED
    if status == 404:
        return NOT_FOUND
    return VENDOR_ERROR


async def get(
    http: httpx.AsyncClient, url: str, budget: Budget, token: SecretValue | None = None
) -> Reply:
    """One GET. ``reason`` is set for any non-2xx status, a 204 or an oversized body.

    ``token`` is sent only to the API host; a report download link is signed and is fetched
    without any credential.
    """
    budget.spend()
    headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": _API_VERSION}
    if token is not None:
        headers["Authorization"] = f"Bearer {token.reveal()}"
    async with http.stream("GET", url, headers=headers) as response:
        retry = _retry_after(response)
        if response.status_code == 429 or (response.status_code == 403 and retry is not None):
            raise RateLimitedError(retry if retry is not None else 60, reason="rate_limited")
        if response.status_code == 204:
            return Reply(reason=NO_CONTENT)
        if not 200 <= response.status_code < 300:
            return Reply(reason=_reason(response))
        chunks: list[bytes] = []
        size = 0
        async for chunk in response.aiter_bytes():
            size += len(chunk)
            if size > MAX_BODY_BYTES:
                return Reply(reason=TOO_LARGE)
            chunks.append(chunk)
        return Reply(content=b"".join(chunks))
