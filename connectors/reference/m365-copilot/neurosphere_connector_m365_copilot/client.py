"""Bounded, reason-coded GETs over the runner's egress-guarded client.

A response becomes bytes or a reason code; a body is never logged, kept past the call or raised.
A 429 raises ``RateLimitedError`` so the run stops and the runner backs off: nothing is retried
here. An error body is read only to match a documented Management Activity API error code
(AF20022, AF20023); its text is never copied anywhere.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Final

import httpx
from neurosphere_connector.vault import SecretValue
from neurosphere_core.errors import RateLimitedError

__all__ = [
    "CONSENT_MISSING",
    "MAX_BODY_BYTES",
    "SUBSCRIPTION_DISABLED",
    "SUBSCRIPTION_MISSING",
    "TOO_LARGE",
    "VENDOR_ERROR",
    "Budget",
    "BudgetExhaustedError",
    "Reply",
    "get",
    "json_array",
]

CONSENT_MISSING: Final = "m365_consent_missing"
VENDOR_ERROR: Final = "m365_vendor_error"
TOO_LARGE: Final = "m365_response_too_large"
SUBSCRIPTION_MISSING: Final = "audit_subscription_missing"
SUBSCRIPTION_DISABLED: Final = "audit_subscription_disabled"
MAX_BODY_BYTES: Final = 8 * 1024 * 1024
_NEXT_PAGE_HEADER: Final = "NextPageUri"
_ERROR_CODES: Final = {"AF20022": SUBSCRIPTION_MISSING, "AF20023": SUBSCRIPTION_DISABLED}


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
    next_page: str | None = None
    reason: str | None = None

    @property
    def ok(self) -> bool:
        return self.reason is None


def _retry_after(response: httpx.Response) -> int:
    """Whole seconds from a numeric Retry-After, bounded to an hour; 60 when absent or a date."""
    raw = response.headers.get("Retry-After", "")
    return min(int(raw), 3600) if raw.isdigit() else 60


def _error_reason(status: int, body: bytes) -> str:
    if status in (401, 403):
        return CONSENT_MISSING
    if status == 400:
        try:
            parsed = json.loads(body)
            code = parsed["error"]["code"]
        except (ValueError, KeyError, TypeError):
            return VENDOR_ERROR
        return _ERROR_CODES.get(code, VENDOR_ERROR) if isinstance(code, str) else VENDOR_ERROR
    return VENDOR_ERROR


async def get(http: httpx.AsyncClient, url: str, token: SecretValue, budget: Budget) -> Reply:
    """One GET. ``reason`` is set for any non-2xx status or an oversized body."""
    budget.spend()
    headers = {"Authorization": f"Bearer {token.reveal()}"}
    async with http.stream("GET", url, headers=headers) as response:
        if response.status_code == 429:
            raise RateLimitedError(_retry_after(response), reason="rate_limited")
        chunks: list[bytes] = []
        size = 0
        async for chunk in response.aiter_bytes():
            size += len(chunk)
            if size > MAX_BODY_BYTES:
                return Reply(reason=TOO_LARGE)
            chunks.append(chunk)
        body = b"".join(chunks)
        if not 200 <= response.status_code < 300:
            return Reply(reason=_error_reason(response.status_code, body))
        return Reply(content=body, next_page=response.headers.get(_NEXT_PAGE_HEADER))


def json_array(content: bytes) -> list[object] | None:
    """The body as a JSON array, or None when it is not one."""
    try:
        parsed = json.loads(content)
    except ValueError:
        return None
    return parsed if isinstance(parsed, list) else None
