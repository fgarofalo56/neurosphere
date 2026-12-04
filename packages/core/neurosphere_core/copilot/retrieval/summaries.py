"""Per-domain telemetry summaries for the copilot (PRP-80 item 2).

Plain-text summaries built from the hot day and hour aggregates through ``MetricsReader``. The
CALLER passes domains it has already authorized (``data.read``) and narrowed; this module never
widens that set: it queries only the domains it is given, takes the first ``MAX_SUMMARY_DOMAINS``
and reports the rest in ``domains_omitted``. Every returned point is filtered by ``domain_id``
again even though the query was per domain.

Unknown stays unknown (NS-01): a missing error rate, p95 or amount is written as the word
"unknown", never 0. Cost is not aggregated per agent, so agent summaries say it is reported at
domain level. The summaries keep the aggregate point ids they were built from so the copilot can
cite them. Read only: no container, no worker, no writes.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal

from pydantic import BaseModel, ConfigDict

from neurosphere_core.aggregates.models import (
    AggregateWindow,
    CostPoint,
    Grain,
    Metric,
    QueryResult,
    SubjectPoint,
    bucket_start,
    format_bucket,
    parse_time,
)
from neurosphere_core.copilot.tools.ports import MetricsReader

SUMMARY_CACHE_SECONDS = 300
MAX_SUMMARY_DOMAINS = 5

_HOUR_WINDOW = timedelta(hours=24)
_DAY_WINDOW = timedelta(days=7)
_HOUR_POINTS = 24
_DAY_POINTS = 7
_MAX_SERIES = 50
_AGENT_PREFIX = "agent:"
_DOMAIN_SUBJECT = "domain"
_UNKNOWN = "unknown"


class TelemetrySummary(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    summary_id: str
    domain_id: str
    subject: str
    text: str
    window_start: str
    window_end: str
    grains: tuple[str, ...]
    point_ids: tuple[str, ...]
    as_of: str | None = None


class SummaryBatch(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    summaries: tuple[TelemetrySummary, ...]
    truncated: bool = False
    domains_omitted: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class _CacheEntry:
    stored_at: datetime
    summaries: tuple[TelemetrySummary, ...]
    truncated: bool


def _money(value: Decimal) -> str:
    text = f"{value:f}"
    if "." not in text:
        return f"{text}.00"
    whole, fraction = text.split(".")
    return f"{whole}.{fraction.rstrip('0').ljust(2, '0')}"


def _latest(points: Sequence[SubjectPoint | CostPoint]) -> str | None:
    marks = [p.watermark for p in points if p.watermark is not None]
    if not marks:
        return None
    return max(marks, key=parse_time)


def _agent_points(result: QueryResult, domain: str) -> dict[str, list[SubjectPoint]]:
    """Subject points per ``agent:<id>`` key, dropping anything not of this domain."""
    found: dict[str, list[SubjectPoint]] = {}
    for series in result.series:
        for point in series.points:
            if (
                isinstance(point, SubjectPoint)
                and point.domain_id == domain
                and point.subject_kind == "agent"
                and point.series_key.startswith(_AGENT_PREFIX)
            ):
                found.setdefault(point.series_key, []).append(point)
    return found


def _describe_agent_window(label: str, points: Sequence[SubjectPoint]) -> str:
    if not points:
        return f"{label}: no telemetry in window."
    requests = sum(p.event_count for p in points)
    unknown_outcomes = sum(p.unknown_outcome_count for p in points)
    known = [p for p in points if p.error_count is not None]
    if known:
        errors = sum(p.error_count or 0 for p in known)
        denominator = sum(p.event_count - p.unknown_outcome_count for p in known)
        if denominator > 0:
            rate = f"error rate {errors / denominator:.1%} ({errors} errors)"
        else:
            rate = "error rate unknown"
    else:
        rate = "error rate unknown"
    if unknown_outcomes:
        rate += f", {unknown_outcomes} requests with unknown outcome"
    p95s = [p.p95_ms for p in points if p.p95_ms is not None]
    latency = f"p95 latency {max(p95s)} ms (highest bucket)" if p95s else "p95 latency unknown"
    return f"{label}: {requests} requests, {rate}, {latency}."


def _agent_summary(
    domain: str,
    key: str,
    hours: Sequence[SubjectPoint],
    days: Sequence[SubjectPoint],
    hour_window: AggregateWindow,
    day_window: AggregateWindow,
) -> TelemetrySummary:
    agent = key[len(_AGENT_PREFIX) :]
    points = [*hours, *days]
    text = " ".join(
        (
            f"Agent {agent} in domain {domain}.",
            _describe_agent_window("Last 24 hours (hourly)", hours),
            _describe_agent_window("Last 7 days (daily)", days),
            "Cost is reported at domain level, not per agent.",
        )
    )
    window_key = f"{hour_window.end:%Y%m%dT%H}-{day_window.end:%Y%m%d}"
    return TelemetrySummary(
        summary_id=f"tsum:{domain}:{key}:{window_key}",
        domain_id=domain,
        subject=key,
        text=text,
        window_start=format_bucket(min(hour_window.start, day_window.start)),
        window_end=format_bucket(max(hour_window.end, day_window.end)),
        grains=("hour", "day"),
        point_ids=tuple(sorted(p.id for p in points)),
        as_of=_latest(points),
    )


def _cost_points(result: QueryResult, domain: str) -> list[CostPoint]:
    return [
        point
        for series in result.series
        for point in series.points
        if isinstance(point, CostPoint) and point.domain_id == domain
    ]


def _describe_cost(points: Sequence[CostPoint]) -> str:
    if not points:
        return "Cost: no telemetry in window."
    groups: dict[tuple[str, str], list[CostPoint]] = {}
    for point in points:
        groups.setdefault((point.kind, point.currency), []).append(point)
    parts: list[str] = []
    for kind, currency in sorted(groups):
        group = groups[(kind, currency)]
        amounts = [p.amount for p in group if p.amount is not None]
        if not amounts:
            parts.append(f"{kind} cost unknown ({currency})")
            continue
        entries = sum(p.entry_count for p in group)
        known = sum(p.known_count for p in group)
        total = f"{kind} cost {_money(sum(amounts, Decimal(0)))} {currency}"
        if known < entries or len(amounts) < len(group):
            total += f" (partial: {known} of {entries} entries known)"
        parts.append(total)
    return "Cost over the last 7 days (daily): " + "; ".join(parts) + "."


class TelemetrySummaryBuilder:
    def __init__(
        self,
        reader: MetricsReader,
        *,
        clock: Callable[[], datetime],
        cache_seconds: int = SUMMARY_CACHE_SECONDS,
    ) -> None:
        self._reader = reader
        self._clock = clock
        self._cache_seconds = cache_seconds
        self._cache: dict[tuple[str, str], _CacheEntry] = {}

    async def build(self, customer_id: str, domain_ids: Sequence[str]) -> SummaryBatch:
        ordered = list(dict.fromkeys(domain_ids))
        chosen = ordered[:MAX_SUMMARY_DOMAINS]
        omitted = tuple(ordered[MAX_SUMMARY_DOMAINS:])
        summaries: list[TelemetrySummary] = []
        truncated = False
        for domain in chosen:
            entry = await self._domain(customer_id, domain)
            summaries.extend(entry.summaries)
            truncated = truncated or entry.truncated
        return SummaryBatch(
            summaries=tuple(summaries), truncated=truncated, domains_omitted=omitted
        )

    async def _domain(self, customer_id: str, domain: str) -> _CacheEntry:
        now = self._clock()
        key = (customer_id, domain)
        cached = self._cache.get(key)
        if cached is not None and (now - cached.stored_at).total_seconds() < self._cache_seconds:
            return cached
        entry = await self._compute(customer_id, domain, now)
        self._cache[key] = entry
        return entry

    async def _compute(self, customer_id: str, domain: str, now: datetime) -> _CacheEntry:
        hour_end = bucket_start(now, "hour")
        day_end = bucket_start(now, "day")
        hour_window = AggregateWindow(start=hour_end - _HOUR_WINDOW, end=hour_end)
        day_window = AggregateWindow(start=day_end - _DAY_WINDOW, end=day_end)
        hour_result = await self._query(
            customer_id, domain, "subject", "hour", hour_window, _HOUR_POINTS
        )
        day_result = await self._query(
            customer_id, domain, "subject", "day", day_window, _DAY_POINTS
        )
        cost_result = await self._query(customer_id, domain, "cost", "day", day_window, _DAY_POINTS)
        truncated = hour_result.truncated or day_result.truncated or cost_result.truncated

        hours = _agent_points(hour_result, domain)
        days = _agent_points(day_result, domain)
        summaries = [
            _agent_summary(
                domain, key, hours.get(key, []), days.get(key, []), hour_window, day_window
            )
            for key in sorted({*hours, *days})
        ]
        costs = _cost_points(cost_result, domain)
        agent_note = (
            f"{len(summaries)} agents reported telemetry."
            if summaries
            else "No agent telemetry in window."
        )
        summaries.append(
            TelemetrySummary(
                summary_id=f"tsum:{domain}:{_DOMAIN_SUBJECT}:{day_window.end:%Y%m%d}",
                domain_id=domain,
                subject=_DOMAIN_SUBJECT,
                text=f"Domain {domain}. {_describe_cost(costs)} {agent_note}",
                window_start=format_bucket(day_window.start),
                window_end=format_bucket(day_window.end),
                grains=("day",),
                point_ids=tuple(sorted(p.id for p in costs)),
                as_of=_latest(costs),
            )
        )
        return _CacheEntry(stored_at=now, summaries=tuple(summaries), truncated=truncated)

    async def _query(
        self,
        customer_id: str,
        domain: str,
        metric: Metric,
        grain: Grain,
        window: AggregateWindow,
        max_points: int,
    ) -> QueryResult:
        return await self._reader.query(
            customer_id,
            domain,
            metric,
            grain,
            window,
            max_series=_MAX_SERIES,
            max_points=max_points,
        )
