"""Usage and cost from the Usage and Cost Analytics API (beta; verification file).

One read covers whole UTC days ``[first, end)`` with ``time_bucket_width=1d`` and
``group_by[]=model`` only: never ``actor`` (person-level) and no other dimension. Only days that
end at or before ``data_refreshed_at`` are complete; later days are left for the next run.
A null ``data_refreshed_at`` means no export covers the range: unknown, never zero. Any partial
read (page cap, an unreadable row, an expired cursor) fails the whole read and nothing is emitted.
Buckets with no usage produce no rows, so a complete day without rows yields no report rather than
a zero.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from typing import Final

import httpx
from neurosphere_connector.vault import SecretValue
from pydantic import ValidationError

from neurosphere_connector_anthropic_claude.aggregate import UNSET, Sum, add, known, parse_instant
from neurosphere_connector_anthropic_claude.client import Budget, get_json
from neurosphere_connector_anthropic_claude.hosts import COST_PATH, USAGE_PATH
from neurosphere_connector_anthropic_claude.models import AnalyticsPage, CostRow, UsageRow
from neurosphere_connector_anthropic_claude.reports import Metric, feature_of

__all__ = [
    "MAX_PAGES",
    "AnalyticsResult",
    "ModelUsage",
    "cost_metrics",
    "read_cost",
    "read_usage",
    "usage_metrics",
]

MAX_PAGES: Final = 20
PAGE_SIZE: Final = 1000
NOT_REFRESHED: Final = "analytics_not_refreshed"
UNREADABLE: Final = "analytics_unreadable"
TRUNCATED: Final = "analytics_truncated"


@dataclass(slots=True)
class ModelUsage:
    tokens: Sum = UNSET
    requests: Sum = UNSET


@dataclass(slots=True)
class AnalyticsResult:
    reason: str | None = None
    #: Every day before this one (exclusive) was read completely; None when nothing was.
    complete_until: date | None = None
    usage: dict[date, dict[str, ModelUsage]] = field(default_factory=dict)
    cost_cents: dict[date, dict[str, Decimal]] = field(default_factory=dict)


def _instant(day: date) -> str:
    return datetime.combine(day, time.min, tzinfo=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _params(first: date, end: date, page: str | None) -> list[tuple[str, str]]:
    params = [
        ("starting_at", _instant(first)),
        ("ending_at", _instant(end)),
        ("time_bucket_width", "1d"),
        ("group_by[]", "model"),
        ("order_by", "time"),
        ("order", "asc"),
        ("limit", str(PAGE_SIZE)),
    ]
    if page is not None:
        params.append(("page", page))
    return params


def _bucket_day(starting_at: str, ending_at: str) -> date | None:
    """The UTC day of an exact 1-day bucket, or None for any other shape."""
    start, end = parse_instant(starting_at), parse_instant(ending_at)
    if start is None or end is None or start.time() != time.min:
        return None
    return start.date() if end - start == timedelta(days=1) else None


def _model_feature(model: str | None) -> str:
    return "unattributed" if model is None else feature_of(model)


async def _pages(
    http: httpx.AsyncClient, key: SecretValue, budget: Budget, path: str, first: date, end: date
) -> tuple[str | None, list[dict[str, object]], datetime | None]:
    """(reason, rows, data_refreshed_at) of a complete paged read."""
    rows: list[dict[str, object]] = []
    refreshed: datetime | None = None
    cursor: str | None = None
    for index in range(MAX_PAGES):
        reply = await get_json(http, path, _params(first, end, cursor), budget, key, beta=True)
        if not reply.ok or reply.document is None:
            return reply.reason, [], None
        try:
            page = AnalyticsPage.model_validate(reply.document)
        except ValidationError:
            return UNREADABLE, [], None
        if page.data_refreshed_at is None:
            if index == 0 and not page.data:
                return NOT_REFRESHED, [], None
            return UNREADABLE, [], None
        stamp = parse_instant(page.data_refreshed_at)
        if stamp is None:
            return UNREADABLE, [], None
        # The earliest watermark of any page bounds the whole read.
        refreshed = stamp if refreshed is None else min(refreshed, stamp)
        rows.extend(page.data)
        if not page.has_more:
            return None, rows, refreshed
        if not page.next_page:
            return UNREADABLE, [], None
        cursor = page.next_page
    return TRUNCATED, [], None


def _complete_until(first: date, end: date, refreshed: datetime) -> date:
    """Days ending at or before the refresh watermark are complete."""
    return max(first, min(end, refreshed.date()))


async def read_usage(
    http: httpx.AsyncClient, key: SecretValue, budget: Budget, first: date, end: date
) -> AnalyticsResult:
    reason, rows, refreshed = await _pages(http, key, budget, USAGE_PATH, first, end)
    if reason is not None or refreshed is None:
        return AnalyticsResult(reason=reason or NOT_REFRESHED)
    until = _complete_until(first, end, refreshed)
    out = AnalyticsResult(complete_until=until)
    table: dict[date, dict[str, ModelUsage]] = defaultdict(lambda: defaultdict(ModelUsage))
    for raw in rows:
        try:
            row = UsageRow.model_validate(raw)
        except ValidationError:
            return AnalyticsResult(reason=UNREADABLE)
        day = _bucket_day(row.starting_at, row.ending_at)
        if day is None:
            return AnalyticsResult(reason=UNREADABLE)
        if day >= until:
            continue  # not complete yet: the next run reads it again
        acc = table[day][_model_feature(row.group.model)]
        acc.tokens = add(acc.tokens, row.usage.total_tokens)
        acc.requests = add(acc.requests, row.usage.requests)
    out.usage = {day: dict(models) for day, models in table.items()}
    return out


def _cents(amount: str, currency: str) -> Decimal | None:
    if currency != "USD":
        return None
    try:
        value = Decimal(amount)
    except InvalidOperation:
        return None
    return value if value.is_finite() and value >= 0 else None


async def read_cost(
    http: httpx.AsyncClient, key: SecretValue, budget: Budget, first: date, end: date
) -> AnalyticsResult:
    reason, rows, refreshed = await _pages(http, key, budget, COST_PATH, first, end)
    if reason is not None or refreshed is None:
        return AnalyticsResult(reason=reason or NOT_REFRESHED)
    until = _complete_until(first, end, refreshed)
    out = AnalyticsResult(complete_until=until)
    table: dict[date, dict[str, Decimal]] = defaultdict(lambda: defaultdict(Decimal))
    for raw in rows:
        try:
            row = CostRow.model_validate(raw)
        except ValidationError:
            return AnalyticsResult(reason=UNREADABLE)
        day = _bucket_day(row.starting_at, row.ending_at)
        cents = _cents(row.cost.amount, row.cost.currency)
        if day is None or cents is None:
            return AnalyticsResult(reason=UNREADABLE)
        if day >= until:
            continue
        table[day][_model_feature(row.group.model)] += cents
    out.cost_cents = {day: dict(models) for day, models in table.items()}
    return out


def _sum(values: list[float | None]) -> float | None:
    acc: Sum = UNSET
    for value in values:
        acc = add(acc, value)
    return known(acc)


def usage_metrics(models: dict[str, ModelUsage]) -> list[Metric]:
    """Day totals first, then tokens and requests per model."""
    out = [
        Metric("tokens", _sum([known(m.tokens) for m in models.values()]), "tokens"),
        Metric("interactions", _sum([known(m.requests) for m in models.values()])),
    ]
    for feature in sorted(models):
        acc = models[feature]
        out.append(Metric("tokens", known(acc.tokens), "tokens", feature))
        out.append(Metric("interactions", known(acc.requests), "count", feature))
    return out


def cost_metrics(models: dict[str, Decimal]) -> list[Metric]:
    """USD (the vendor reports fractional cents): the day total, then per model."""
    total = sum(models.values(), Decimal(0))
    out = [Metric("cost", float(total / 100), "currency")]
    for feature in sorted(models):
        out.append(Metric("cost", float(models[feature] / 100), "currency", feature))
    return out
