"""Bounded, reason-coded calls to the Statement Execution API over the runner's guarded client.

One ``POST /api/2.0/sql/statements`` runs a FIXED statement (``queries.py``) with bound
parameters; ``GET`` follows the documented ``next_chunk_internal_link`` (a relative path under
``/api/2.0/sql/statements/``, anything else is refused). A response becomes rows or a reason code:
a body is never kept, logged or raised. HTTP 429 raises ``RateLimitedError`` so the run stops and
the runner backs off; nothing is retried here.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Final

import httpx
from neurosphere_connector.vault import SecretValue
from neurosphere_core.errors import RateLimitedError

from neurosphere_connector_unity_catalog.queries import ALL_STATEMENTS

__all__ = [
    "CONSENT_MISSING",
    "MAX_CHUNKS",
    "NOT_FOUND",
    "ROW_LIMIT",
    "STATEMENTS_PATH",
    "STATEMENT_FAILED",
    "VENDOR_ERROR",
    "Budget",
    "BudgetExhaustedError",
    "StatementOutcome",
    "run_statement",
]

CONSENT_MISSING: Final = "unity_consent_missing"
NOT_FOUND: Final = "unity_not_found"
VENDOR_ERROR: Final = "unity_vendor_error"
STATEMENT_FAILED: Final = "unity_statement_failed"
STATEMENTS_PATH: Final = "/api/2.0/sql/statements"
ROW_LIMIT: Final = 5000
MAX_CHUNKS: Final = 4
WAIT_TIMEOUT: Final = "30s"
_MAX_CELL: Final = 1024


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


@dataclass(slots=True)
class StatementOutcome:
    rows: list[tuple[str | None, ...]] = field(default_factory=list)
    complete: bool = True
    reason: str | None = None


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


def _cell(value: object) -> str | None:
    return value if isinstance(value, str) and len(value) <= _MAX_CELL else None


def _rows(data: object, width: int) -> list[tuple[str | None, ...]] | None:
    """Rows of exactly ``width`` cells (the fixed select list); ``None`` for another shape."""
    if data is None:
        return []
    if not isinstance(data, list):
        return None
    out: list[tuple[str | None, ...]] = []
    for row in data:
        if not isinstance(row, list) or len(row) < width:
            return None
        out.append(tuple(_cell(v) for v in row[:width]))
    return out


def _chunk_link(value: object) -> str | None:
    if not isinstance(value, str) or not value.startswith(STATEMENTS_PATH + "/"):
        return None
    if "?" in value or "#" in value or "//" in value or ".." in value:
        return None
    return value


async def run_statement(
    http: httpx.AsyncClient,
    host: str,
    warehouse: str,
    statement: str,
    parameters: Mapping[str, str],
    width: int,
    token: SecretValue,
    budget: Budget,
) -> StatementOutcome:
    """Run one fixed statement and read up to ``MAX_CHUNKS`` result chunks."""
    if statement not in ALL_STATEMENTS:
        raise ValueError("only the fixed statements in queries.py are run")
    out = StatementOutcome()
    payload: dict[str, Any] = {
        "warehouse_id": warehouse,
        "statement": statement,
        "parameters": [{"name": k, "value": v} for k, v in sorted(parameters.items())],
        "wait_timeout": WAIT_TIMEOUT,
        "on_wait_timeout": "CANCEL",
        "format": "JSON_ARRAY",
        "disposition": "INLINE",
        "row_limit": ROW_LIMIT,
    }
    budget.spend()
    body, reason = _outcome(
        await http.post(f"https://{host}{STATEMENTS_PATH}", json=payload, headers=_headers(token))
    )
    if body is None:
        return StatementOutcome(complete=False, reason=reason)
    state = body.get("status")
    if not isinstance(state, Mapping) or state.get("state") != "SUCCEEDED":
        return StatementOutcome(complete=False, reason=STATEMENT_FAILED)
    manifest = body.get("manifest")
    if isinstance(manifest, Mapping) and manifest.get("truncated") is True:
        out.complete = False
    result = body.get("result")
    result = result if isinstance(result, Mapping) else {}
    chunks = 1
    while True:
        rows = _rows(result.get("data_array"), width)
        if rows is None:
            out.complete, out.reason = False, out.reason or VENDOR_ERROR
            return out
        out.rows.extend(rows)
        raw_link = result.get("next_chunk_internal_link")
        if raw_link is None:
            return out
        link = _chunk_link(raw_link)
        if link is None:
            out.complete, out.reason = False, out.reason or VENDOR_ERROR
            return out
        if chunks >= MAX_CHUNKS:
            out.complete = False  # chunk cap reached with more data
            return out
        budget.spend()
        chunk, failure = _outcome(await http.get(f"https://{host}{link}", headers=_headers(token)))
        if chunk is None:
            out.complete, out.reason = False, out.reason or failure
            return out
        result, chunks = chunk, chunks + 1
