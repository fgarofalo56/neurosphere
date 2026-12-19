"""Bounded, reason-coded READ calls over the runner's egress-guarded client.

The only verbs here are the documented read calls: a ``POST`` to the search endpoint (a query, it
changes nothing in Purview) and ``GET`` for lineage. A response becomes data or a reason code; a
body is never kept, logged or raised. A 429 raises ``RateLimitedError`` so the run stops and the
runner backs off: nothing is retried here.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final

import httpx
from neurosphere_connector.vault import SecretValue
from neurosphere_core.errors import RateLimitedError

__all__ = [
    "CONSENT_MISSING",
    "NOT_FOUND",
    "VENDOR_ERROR",
    "Budget",
    "BudgetExhaustedError",
    "get_json",
    "post_json",
]

CONSENT_MISSING: Final = "purview_consent_missing"
NOT_FOUND: Final = "purview_not_found"
VENDOR_ERROR: Final = "purview_vendor_error"


class BudgetExhaustedError(Exception):
    def __init__(self) -> None:
        super().__init__("request budget exhausted")


@dataclass(slots=True)
class Budget:
    remaining: int

    def spend(self) -> None:
        if self.remaining <= 0:
            raise BudgetExhaustedError
        self.remaining -= 1


def _retry_after(response: httpx.Response) -> int:
    raw = response.headers.get("Retry-After", "")
    return min(int(raw), 3600) if raw.isdigit() else 60


def _outcome(response: httpx.Response) -> tuple[Mapping[str, Any] | None, str | None]:
    status = response.status_code
    if status == 429:
        raise RateLimitedError(_retry_after(response), reason="rate_limited")
    if status in (401, 403):
        return None, CONSENT_MISSING
    if status == 404:
        return None, NOT_FOUND
    if status >= 400:
        return None, VENDOR_ERROR
    try:
        body = response.json()
    except ValueError:
        return None, VENDOR_ERROR
    return (body, None) if isinstance(body, Mapping) else (None, VENDOR_ERROR)


def _headers(token: SecretValue) -> dict[str, str]:
    return {"Authorization": f"Bearer {token.reveal()}"}


async def get_json(
    http: httpx.AsyncClient, url: str, token: SecretValue, budget: Budget
) -> tuple[Mapping[str, Any] | None, str | None]:
    budget.spend()
    return _outcome(await http.get(url, headers=_headers(token)))


async def post_json(
    http: httpx.AsyncClient,
    url: str,
    payload: Mapping[str, Any],
    token: SecretValue,
    budget: Budget,
) -> tuple[Mapping[str, Any] | None, str | None]:
    """The Discovery query: a read-only search."""
    budget.spend()
    return _outcome(await http.post(url, json=dict(payload), headers=_headers(token)))
