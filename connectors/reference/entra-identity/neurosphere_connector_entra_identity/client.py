"""Bounded, reason-coded GETs over the runner's egress-guarded client.

A response becomes items or a reason code; a body is never kept, logged or raised. Paging follows
``@odata.nextLink`` (Graph) or ``nextLink`` (ARM) only to the host of the first request, and
stops at a page cap (``truncated``). A 429 raises ``RateLimitedError`` so the run stops and the
runner backs off: nothing is retried here.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Final
from urllib.parse import urlsplit

import httpx
from neurosphere_connector.vault import SecretValue
from neurosphere_core.errors import RateLimitedError

__all__ = [
    "CONSENT_MISSING",
    "MAX_PAGES_PER_LIST",
    "NOT_FOUND",
    "VENDOR_ERROR",
    "Budget",
    "BudgetExhaustedError",
    "ListResult",
    "get_list",
    "get_object",
]

CONSENT_MISSING: Final = "identity_consent_missing"
NOT_FOUND: Final = "identity_not_found"
VENDOR_ERROR: Final = "identity_vendor_error"
MAX_PAGES_PER_LIST: Final = 10
_NEXT_KEYS: Final = ("@odata.nextLink", "nextLink")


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
class ListResult:
    items: list[Mapping[str, Any]] = field(default_factory=list)
    reason: str | None = None
    truncated: bool = False

    @property
    def ok(self) -> bool:
        return self.reason is None


def _retry_after(response: httpx.Response) -> int:
    """Whole seconds from a numeric Retry-After, bounded to an hour; 60 when absent or a date."""
    raw = response.headers.get("Retry-After", "")
    return min(int(raw), 3600) if raw.isdigit() else 60


def _reason(response: httpx.Response) -> str | None:
    status = response.status_code
    if status == 429:
        raise RateLimitedError(_retry_after(response), reason="rate_limited")
    if status in (401, 403):
        return CONSENT_MISSING
    if status == 404:
        return NOT_FOUND
    if status >= 400:
        return VENDOR_ERROR
    return None


async def _get(
    http: httpx.AsyncClient, url: str, token: SecretValue, budget: Budget
) -> tuple[Mapping[str, Any] | None, str | None]:
    budget.spend()
    response = await http.get(url, headers={"Authorization": f"Bearer {token.reveal()}"})
    reason = _reason(response)
    if reason is not None:
        return None, reason
    try:
        body = response.json()
    except ValueError:
        return None, VENDOR_ERROR
    return (body, None) if isinstance(body, Mapping) else (None, VENDOR_ERROR)


async def get_object(
    http: httpx.AsyncClient, url: str, token: SecretValue, budget: Budget
) -> tuple[Mapping[str, Any] | None, str | None]:
    """One object, or a reason code."""
    return await _get(http, url, token, budget)


async def get_list(
    http: httpx.AsyncClient, url: str, token: SecretValue, budget: Budget
) -> ListResult:
    """Every item of a paged list (``value``), bounded by ``MAX_PAGES_PER_LIST``."""
    host = urlsplit(url).hostname
    result = ListResult()
    next_url: str | None = url
    pages = 0
    while next_url is not None:
        if pages >= MAX_PAGES_PER_LIST:
            result.truncated = True
            return result
        body, reason = await _get(http, next_url, token, budget)
        pages += 1
        if reason is not None or body is None:
            result.reason = reason or VENDOR_ERROR
            return result
        values = body.get("value")
        if not isinstance(values, list):
            result.reason = VENDOR_ERROR
            return result
        result.items.extend(v for v in values if isinstance(v, Mapping))
        link = next((body.get(k) for k in _NEXT_KEYS if isinstance(body.get(k), str)), None)
        if link is None:
            return result
        parts = urlsplit(link)
        if parts.scheme != "https" or parts.hostname != host:
            # A paging link to another host is not followed: the list is incomplete.
            result.truncated = True
            return result
        next_url = link
    return result
