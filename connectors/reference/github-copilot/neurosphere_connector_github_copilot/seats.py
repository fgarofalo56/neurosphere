"""Seat counts from ``GET /orgs/{org}/copilot/billing/seats`` (verification file).

Only counts leave this module. Each seat's numeric assignee id passes ``pseudonymize`` in memory
and is used to count distinct seats; no login, name or email is modelled, kept or returned.
A listing that was cut short (page cap, unreadable seat, fewer seats than ``total_seats``) is
``truncated``: the caller emits nothing for it, never a partial count.
"""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Final

import httpx
from neurosphere_connector.sinks import Pseudonymizer
from neurosphere_connector.vault import SecretValue
from pydantic import ValidationError

from neurosphere_connector_github_copilot.client import Budget, get
from neurosphere_connector_github_copilot.hosts import seats_url
from neurosphere_connector_github_copilot.models import Seat, SeatPage

__all__ = ["ACTIVE_WINDOW", "MAX_PAGES", "SeatResult", "read_seats"]

MAX_PAGES: Final = 60
PAGE_SIZE: Final = 100
ACTIVE_WINDOW: Final = timedelta(days=28)
SEATS_TRUNCATED: Final = "seats_truncated"
SEATS_UNREADABLE: Final = "seats_unreadable"


@dataclass(slots=True)
class SeatResult:
    reason: str | None = None
    seats: int = 0
    active: int = 0
    pending_cancellation: int = 0
    by_plan: Counter[str] = field(default_factory=Counter)

    @property
    def complete(self) -> bool:
        return self.reason is None


def _instant(raw: str | None) -> datetime | None:
    try:
        moment = datetime.fromisoformat((raw or "").replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


async def read_seats(
    http: httpx.AsyncClient,
    token: SecretValue,
    budget: Budget,
    org: str,
    pseudonymize: Pseudonymizer,
    now: datetime,
) -> SeatResult:
    result = SeatResult()
    ids: set[str] = set()
    raw_seen = 0
    total: int | None = None
    floor = now - ACTIVE_WINDOW
    for page in range(1, MAX_PAGES + 1):
        reply = await get(http, seats_url(org, page), budget, token)
        if not reply.ok:
            return SeatResult(reason=reply.reason)
        try:
            parsed = SeatPage.model_validate(json.loads(reply.content))
        except (ValueError, ValidationError):
            return SeatResult(reason=SEATS_UNREADABLE)
        total = parsed.total_seats if parsed.total_seats is not None else total
        for raw in parsed.seats:
            raw_seen += 1
            try:
                seat = Seat.model_validate(raw)
            except ValidationError:
                return SeatResult(reason=SEATS_UNREADABLE)
            key = pseudonymize(str(seat.assignee.id))
            if key in ids:
                continue
            ids.add(key)
            result.by_plan[seat.plan] += 1
            result.pending_cancellation += seat.pending_cancellation_date is not None
            last = _instant(seat.last_activity_at)
            result.active += last is not None and last >= floor
        if len(parsed.seats) < PAGE_SIZE:
            break
    else:
        return SeatResult(reason=SEATS_TRUNCATED)
    if total is not None and raw_seen < total:
        return SeatResult(reason=SEATS_TRUNCATED)
    result.seats = len(ids)
    return result
