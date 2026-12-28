"""Interaction audit metadata from the Office 365 Management Activity API (verification file).

One call reads ONE availability window of ``Audit.General`` content (start inclusive, end
exclusive, as documented) and returns counts only: interactions by Copilot surface, interactions
that went through an agent and distinct users (by pseudonym, in memory). No record, user id,
agent id, file name or text is kept. A window that hits a cap is ``truncated`` (a recorded gap);
any read error stops the run so the same window is retried next time.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Final
from urllib.parse import urlsplit

import httpx
from neurosphere_connector.sinks import Pseudonymizer
from neurosphere_connector.vault import SecretValue
from pydantic import ValidationError

from neurosphere_connector_m365_copilot.client import Budget, Reply, get, json_array
from neurosphere_connector_m365_copilot.hosts import MANAGE_HOST, audit_content_path, audit_list_url
from neurosphere_connector_m365_copilot.models import InteractionRecord

__all__ = [
    "MAX_BLOBS_PER_WINDOW",
    "MAX_PAGES_PER_WINDOW",
    "MIN_SPLIT",
    "WindowResult",
    "read_split_window",
    "read_window",
]

MAX_PAGES_PER_WINDOW: Final = 5
MAX_BLOBS_PER_WINDOW: Final = 40
MIN_SPLIT: Final = timedelta(minutes=15)
_TIME: Final = "%Y-%m-%dT%H:%M:%S"


@dataclass(slots=True)
class WindowResult:
    reason: str | None = None  # a read error: stop the run, do not advance
    truncated: bool = False  # a cap was hit: a recorded gap
    blobs: int = 0
    interactions: Counter[str] = field(default_factory=Counter)
    agent_interactions: int = 0
    users: set[str] = field(default_factory=set)
    skipped_records: int = 0
    over_cap: bool = False  # truncated by the page or blob cap: a shorter window may fit
    listed: int = 0  # blobs an over-cap window listed (at least this many)

    def add(self, other: WindowResult) -> None:
        self.blobs += other.blobs
        self.interactions.update(other.interactions)
        self.agent_interactions += other.agent_interactions
        self.users |= other.users
        self.skipped_records += other.skipped_records

    @property
    def total(self) -> int:
        return sum(self.interactions.values())


def _on_manage_host(url: str, prefix: str) -> bool:
    parts = urlsplit(url)
    return (
        parts.scheme == "https"
        and parts.hostname == MANAGE_HOST
        and parts.port is None
        and parts.path.startswith(prefix)
    )


async def read_split_window(
    http: httpx.AsyncClient,
    token: SecretValue,
    budget: Budget,
    tenant_id: str,
    start: datetime,
    end: datetime,
    pseudonymize: Pseudonymizer,
    *,
    listed: int,
) -> WindowResult:
    """A window ``read_window`` found over a cap, read as two halves (each split again if needed).

    The halves are added up, so the result covers ``start`` to ``end`` as one window. It is
    ``truncated`` when a :data:`MIN_SPLIT` slice is still over the cap, or when ``budget`` cannot
    pay for two listings and the ``listed`` blobs (nothing is requested then), and carries the
    ``reason`` of a failed read.
    """
    if end - start <= MIN_SPLIT or budget.remaining < listed + 2:
        return WindowResult(truncated=True)
    middle = start + (end - start) / 2
    total = WindowResult()
    for low, high in ((start, middle), (middle, end)):
        part = await read_window(http, token, budget, tenant_id, low, high, pseudonymize)
        if part.over_cap:
            part = await read_split_window(
                http, token, budget, tenant_id, low, high, pseudonymize, listed=part.listed
            )
        if part.reason is not None or part.truncated:
            return part
        total.add(part)
    return total


async def read_window(
    http: httpx.AsyncClient,
    token: SecretValue,
    budget: Budget,
    tenant_id: str,
    start: datetime,
    end: datetime,
    pseudonymize: Pseudonymizer,
) -> WindowResult:
    result = WindowResult()
    prefix = audit_content_path(tenant_id)
    uris: list[str] = []
    next_url: str | None = audit_list_url(tenant_id, start.strftime(_TIME), end.strftime(_TIME))
    pages = 0
    while next_url is not None:
        if pages >= MAX_PAGES_PER_WINDOW:
            result.over_cap, result.listed = not result.truncated, len(uris)
            result.truncated = True
            return result
        reply: Reply = await get(http, next_url, token, budget)
        pages += 1
        if not reply.ok:
            result.reason = reply.reason
            return result
        listing = json_array(reply.content)
        if listing is None:
            result.reason = "m365_vendor_error"
            return result
        for item in listing:
            uri = item.get("contentUri") if isinstance(item, dict) else None
            if isinstance(uri, str) and _on_manage_host(uri, prefix):
                uris.append(uri)
            else:
                # A blob that cannot be read safely leaves the window incomplete.
                result.truncated = True
        if (
            next_url
            and reply.next_page is not None
            and not _on_manage_host(reply.next_page, prefix)
        ):
            result.truncated = True
            return result
        next_url = reply.next_page
    if result.truncated or len(uris) > MAX_BLOBS_PER_WINDOW:
        result.over_cap, result.listed = not result.truncated, len(uris)
        result.truncated = True
        return result
    result.blobs = len(uris)
    for uri in uris:
        blob = await get(http, uri, token, budget)
        if not blob.ok:
            result.reason = blob.reason
            return result
        records = json_array(blob.content)
        if records is None:
            result.reason = "m365_vendor_error"
            return result
        for raw in records:
            try:
                record = InteractionRecord.model_validate(raw)
            except ValidationError:
                result.skipped_records += 1
                continue
            if not record.is_copilot_interaction:
                result.skipped_records += 1
                continue
            result.interactions[record.app_host] += 1
            result.agent_interactions += record.has_agent
            if record.user_id and record.user_id.strip():
                result.users.add(pseudonymize(record.user_id))
    return result
