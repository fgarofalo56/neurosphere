"""Bounded, reason-coded GETs over the runner's egress-guarded client.

A response becomes parsed JSON or a reason code; a body is never logged, kept past the call or
raised. A 429 raises ``RateLimitedError`` so the run stops and the runner backs off: nothing is
retried here. Error bodies are never read. The key goes only in the ``x-api-key`` header of a
request to the one allowed host.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

import httpx
from neurosphere_connector.vault import SecretValue
from neurosphere_core.errors import RateLimitedError

from neurosphere_connector_anthropic_claude.hosts import url

__all__ = [
    "ANALYTICS_BETA",
    "ANTHROPIC_VERSION",
    "CREDENTIAL_REJECTED",
    "CURSOR_EXPIRED",
    "MAX_BODY_BYTES",
    "NOT_FOUND",
    "TOO_LARGE",
    "UNREADABLE",
    "VENDOR_ERROR",
    "Budget",
    "BudgetExhaustedError",
    "Reply",
    "get_json",
]

CREDENTIAL_REJECTED: Final = "credential_rejected"
NOT_FOUND: Final = "anthropic_not_found"
VENDOR_ERROR: Final = "anthropic_vendor_error"
BAD_REQUEST: Final = "anthropic_request_refused"
CURSOR_EXPIRED: Final = "anthropic_cursor_expired"
TOO_LARGE: Final = "anthropic_response_too_large"
UNREADABLE: Final = "anthropic_response_unreadable"
MAX_BODY_BYTES: Final = 16 * 1024 * 1024
#: The version every documented example sends (verification file).
ANTHROPIC_VERSION: Final = "2026-10-21"
#: The beta header the Usage and Cost Analytics API requires (verification file).
ANALYTICS_BETA: Final = "analytics-usage-cost-2026-08-24"
_USER_AGENT: Final = "NeuroSphere-Connector/1.0 (anthropic-claude)"

Params = Sequence[tuple[str, str]]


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
    document: Mapping[str, Any] | None = None
    reason: str | None = None

    @property
    def ok(self) -> bool:
        return self.reason is None and self.document is not None


def _retry_after(response: httpx.Response) -> int:
    """Whole seconds from a numeric Retry-After, bounded to an hour; 60 when absent."""
    raw = response.headers.get("Retry-After", "")
    return min(int(raw), 3600) if raw.isdigit() else 60


def _reason(status: int) -> str:
    if status in (401, 403):
        return CREDENTIAL_REJECTED
    if status == 404:
        return NOT_FOUND
    if status == 410:
        return CURSOR_EXPIRED
    if status == 400:
        return BAD_REQUEST
    return VENDOR_ERROR


async def get_json(
    http: httpx.AsyncClient,
    path: str,
    params: Params,
    budget: Budget,
    key: SecretValue,
    *,
    beta: bool = False,
) -> Reply:
    """One GET of an allow-listed path. ``reason`` is set for any non-200 status, an oversized
    body or a body that is not a JSON object."""
    budget.spend()
    headers = {
        "x-api-key": key.reveal(),
        "anthropic-version": ANTHROPIC_VERSION,
        "accept": "application/json",
        "user-agent": _USER_AGENT,
    }
    if beta:
        headers["anthropic-beta"] = ANALYTICS_BETA
    async with http.stream("GET", url(path), params=list(params), headers=headers) as response:
        if response.status_code == 429:
            raise RateLimitedError(_retry_after(response), reason="rate_limited")
        if response.status_code != 200:
            return Reply(reason=_reason(response.status_code))
        chunks: list[bytes] = []
        size = 0
        async for chunk in response.aiter_bytes():
            size += len(chunk)
            if size > MAX_BODY_BYTES:
                return Reply(reason=TOO_LARGE)
            chunks.append(chunk)
    try:
        document = json.loads(b"".join(chunks))
    except ValueError:
        return Reply(reason=UNREADABLE)
    if not isinstance(document, dict):
        return Reply(reason=UNREADABLE)
    return Reply(document=document)
