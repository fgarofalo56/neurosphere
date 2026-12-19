"""Organization usage aggregates from the Copilot metrics report API (verification file).

The API answers with ``download_links``; each link is fetched only when it is https on the
GitHub-owned download domain, without any credential. The report content is read through the
``DayRecord`` allow-list, so per-user and breakdown fields never leave this module. A 204 means
"no report", never zero. Anything partial (a refused link, an unreadable file) fails the whole
read: no row is emitted for a report that is not entirely understood.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Final

import httpx
from neurosphere_connector.vault import SecretValue
from pydantic import BaseModel, ConfigDict, ValidationError

from neurosphere_connector_github_copilot.client import NO_CONTENT, Budget, get
from neurosphere_connector_github_copilot.hosts import download_link_ok, usage_url
from neurosphere_connector_github_copilot.models import DayRecord

__all__ = ["MAX_LINKS", "MAX_RECORDS", "MetricsResult", "parse_report_file", "read_metrics"]

MAX_LINKS: Final = 5
MAX_RECORDS: Final = 400
UNAVAILABLE: Final = "usage_report_unavailable"
UNREADABLE: Final = "usage_report_unreadable"
HOST_REJECTED: Final = "download_link_host_rejected"


class _Index(BaseModel):
    model_config = ConfigDict(extra="ignore")
    download_links: list[str]


@dataclass(slots=True)
class MetricsResult:
    reason: str | None = None
    days: dict[date, DayRecord] = field(default_factory=dict)


def _records_of(document: Any) -> list[Any] | None:
    if isinstance(document, dict):
        if isinstance(document.get("day_totals"), list):
            return document["day_totals"]
        return [document] if "day" in document else []
    if isinstance(document, list):
        out: list[Any] = []
        for item in document:
            nested = _records_of(item)
            if nested is None:
                return None
            out.extend(nested)
        return out
    return None


def parse_report_file(content: bytes) -> list[DayRecord] | None:
    """Daily records of one report file (one JSON document or NDJSON), or None if unreadable."""
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        return None
    text = text.strip()
    try:
        raw = _records_of(json.loads(text))
    except ValueError:
        raw = []
        for line in text.splitlines():
            if not line.strip():
                continue
            try:
                part = _records_of(json.loads(line))
            except ValueError:
                return None
            if part is None:
                return None
            raw.extend(part)
    if raw is None or len(raw) > MAX_RECORDS:
        return None
    records: list[DayRecord] = []
    for item in raw:
        try:
            records.append(DayRecord.model_validate(item))
        except ValidationError:
            return None
    return records


async def read_metrics(
    http: httpx.AsyncClient, token: SecretValue, budget: Budget, org: str
) -> MetricsResult:
    index = await get(http, usage_url(org), budget, token)
    if not index.ok:
        return MetricsResult(reason=UNAVAILABLE if index.reason == NO_CONTENT else index.reason)
    try:
        links = _Index.model_validate(json.loads(index.content)).download_links
    except (ValueError, ValidationError):
        return MetricsResult(reason=UNREADABLE)
    if not links or len(links) > MAX_LINKS:
        return MetricsResult(reason=UNREADABLE if links else UNAVAILABLE)
    if not all(download_link_ok(link) for link in links):
        return MetricsResult(reason=HOST_REJECTED)
    result = MetricsResult()
    for link in links:
        reply = await get(http, link, budget)
        if not reply.ok:
            return MetricsResult(reason=reply.reason)
        records = parse_report_file(reply.content)
        if records is None:
            return MetricsResult(reason=UNREADABLE)
        for record in records:
            try:
                result.days[date.fromisoformat(record.day)] = record
            except ValueError:
                return MetricsResult(reason=UNREADABLE)
    return result
