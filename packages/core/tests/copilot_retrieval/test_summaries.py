"""PRP-80 item 2: telemetry summaries (unknown stays unknown, cache, domain scoping)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from neurosphere_core.aggregates.models import (
    AggregateSeries,
    AggregateWindow,
    CostPoint,
    Grain,
    Metric,
    QueryResult,
    SubjectPoint,
)
from neurosphere_core.copilot.retrieval.summaries import (
    MAX_SUMMARY_DOMAINS,
    SUMMARY_CACHE_SECONDS,
    TelemetrySummaryBuilder,
)

NOW = datetime(2026, 12, 3, 14, 30, tzinfo=UTC)
CUSTOMER = "cust-1"


class Clock:
    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> datetime:
        return self.now


def _subject(
    domain: str,
    agent: str,
    grain: Grain,
    point_id: str,
    *,
    events: int = 100,
    error_count: int | None = 5,
    error_rate: float | None = 0.05,
    p95: int | None = 250,
    unknown_outcomes: int = 0,
    customer: str = CUSTOMER,
    watermark: str | None = "2026-12-03T13:00:00Z",
) -> SubjectPoint:
    return SubjectPoint(
        id=point_id,
        customer_id=customer,
        domain_id=domain,
        grain=grain,
        bucket_start="2026-12-03T10:00:00Z",
        series_key=f"agent:{agent}",
        watermark=watermark,
        complete=True,
        subject_kind="agent",
        subject_key=f"agent:{agent}",
        event_count=events,
        missing_duration_count=0,
        unknown_outcome_count=unknown_outcomes,
        error_count=error_count,
        error_rate=error_rate,
        p95_ms=p95,
    )


def _cost(
    domain: str, kind: str, point_id: str, amount: str | None, currency: str = "USD"
) -> CostPoint:
    return CostPoint(
        id=point_id,
        customer_id=CUSTOMER,
        domain_id=domain,
        grain="day",
        bucket_start="2026-12-02T00:00:00Z",
        series_key=f"{kind}:{currency}",
        watermark="2026-12-02T23:00:00Z",
        complete=amount is not None,
        kind="estimated" if kind == "estimated" else "invoiced",
        currency=currency,
        amount=None if amount is None else Decimal(amount),
        entry_count=4,
        known_count=0 if amount is None else 4,
    )


def _result(points: list[SubjectPoint | CostPoint], *, truncated: bool = False) -> QueryResult:
    by_key: dict[str, list[SubjectPoint | CostPoint]] = {}
    for point in points:
        by_key.setdefault(point.series_key, []).append(point)
    return QueryResult(
        series=tuple(
            AggregateSeries(key=key, points=tuple(items)) for key, items in sorted(by_key.items())
        ),
        truncated=truncated,
    )


class SpyReader:
    def __init__(self) -> None:
        self.data: dict[tuple[str, str, str, str], QueryResult] = {}
        self.calls: list[tuple[str, str, str, str]] = []

    def put(self, customer: str, domain: str, metric: str, grain: str, result: QueryResult) -> None:
        self.data[(customer, domain, metric, grain)] = result

    async def query(
        self,
        customer_id: str,
        domain_id: str,
        metric: Metric,
        grain: Grain,
        window: AggregateWindow,
        *,
        max_series: int,
        max_points: int,
    ) -> QueryResult:
        assert 1 <= max_series <= 50
        assert 1 <= max_points <= 2160
        self.calls.append((customer_id, domain_id, metric, grain))
        return self.data.get(
            (customer_id, domain_id, metric, grain), QueryResult(series=(), truncated=False)
        )


def _builder(reader: SpyReader, clock: Clock | None = None) -> TelemetrySummaryBuilder:
    return TelemetrySummaryBuilder(reader, clock=clock or Clock())


def _seed_domain(reader: SpyReader, domain: str, *, customer: str = CUSTOMER) -> None:
    reader.put(
        customer,
        domain,
        "subject",
        "hour",
        _result([_subject(domain, "alpha", "hour", f"{domain}-h1", customer=customer)]),
    )
    reader.put(
        customer,
        domain,
        "subject",
        "day",
        _result([_subject(domain, "alpha", "day", f"{domain}-d1", events=700, customer=customer)]),
    )


@pytest.mark.asyncio
async def test_agent_summary_has_requests_error_rate_p95_and_point_ids() -> None:
    reader = SpyReader()
    _seed_domain(reader, "dom-a")
    reader.put(
        CUSTOMER,
        "dom-a",
        "cost",
        "day",
        _result(
            [
                _cost("dom-a", "estimated", "c-est", "12.50"),
                _cost("dom-a", "invoiced", "c-inv", "11.00"),
            ]
        ),
    )
    batch = await _builder(reader).build(CUSTOMER, ["dom-a"])
    agent, domain = batch.summaries
    assert agent.subject == "agent:alpha"
    assert agent.summary_id.startswith("tsum:dom-a:agent:alpha:")
    assert "100 requests" in agent.text and "700 requests" in agent.text
    assert "error rate 5.0%" in agent.text
    assert "p95 latency 250 ms" in agent.text
    assert "reported at domain level" in agent.text
    assert agent.point_ids == ("dom-a-d1", "dom-a-h1")
    assert agent.grains == ("hour", "day")
    assert agent.as_of == "2026-12-03T13:00:00Z"
    assert agent.window_end == "2026-12-03T14:00:00Z"
    assert domain.subject == "domain"
    assert "estimated cost 12.50 USD" in domain.text
    assert "invoiced cost 11.00 USD" in domain.text
    assert domain.point_ids == ("c-est", "c-inv")
    assert not batch.truncated and batch.domains_omitted == ()


@pytest.mark.asyncio
async def test_unknown_values_are_written_as_unknown_never_zero() -> None:
    reader = SpyReader()
    reader.put(
        CUSTOMER,
        "dom-a",
        "subject",
        "hour",
        _result(
            [
                _subject(
                    "dom-a",
                    "alpha",
                    "hour",
                    "h1",
                    error_count=None,
                    error_rate=None,
                    p95=None,
                    unknown_outcomes=100,
                )
            ]
        ),
    )
    reader.put(CUSTOMER, "dom-a", "cost", "day", _result([_cost("dom-a", "estimated", "c1", None)]))
    batch = await _builder(reader).build(CUSTOMER, ["dom-a"])
    agent, domain = batch.summaries
    assert "error rate unknown" in agent.text
    assert "p95 latency unknown" in agent.text
    assert "0.0%" not in agent.text and "0 ms" not in agent.text
    assert "Last 7 days (daily): no telemetry in window." in agent.text
    assert "estimated cost unknown (USD)" in domain.text
    assert "0.00" not in domain.text and "cost 0" not in domain.text


@pytest.mark.asyncio
async def test_domain_without_points_says_no_telemetry() -> None:
    batch = await _builder(SpyReader()).build(CUSTOMER, ["dom-a"])
    (domain,) = batch.summaries
    assert "no telemetry in window" in domain.text
    assert "No agent telemetry in window" in domain.text
    assert domain.point_ids == () and domain.as_of is None


@pytest.mark.asyncio
async def test_domain_not_passed_in_is_never_queried() -> None:
    reader = SpyReader()
    _seed_domain(reader, "dom-a")
    _seed_domain(reader, "dom-secret")
    await _builder(reader).build(CUSTOMER, ["dom-a"])
    assert reader.calls
    assert {call[1] for call in reader.calls} == {"dom-a"}


@pytest.mark.asyncio
async def test_points_of_another_domain_are_dropped() -> None:
    reader = SpyReader()
    reader.put(
        CUSTOMER,
        "dom-a",
        "subject",
        "hour",
        _result(
            [
                _subject("dom-a", "alpha", "hour", "mine"),
                _subject("dom-other", "intruder", "hour", "foreign"),
            ]
        ),
    )
    reader.put(
        CUSTOMER,
        "dom-a",
        "cost",
        "day",
        _result([_cost("dom-other", "estimated", "foreign-cost", "999")]),
    )
    batch = await _builder(reader).build(CUSTOMER, ["dom-a"])
    ids = {pid for s in batch.summaries for pid in s.point_ids}
    assert ids == {"mine"}
    assert all("intruder" not in s.text and "999" not in s.text for s in batch.summaries)
    assert [s.subject for s in batch.summaries] == ["agent:alpha", "domain"]


@pytest.mark.asyncio
async def test_domain_cap_builds_five_and_reports_the_rest() -> None:
    reader = SpyReader()
    domains = [f"dom-{i}" for i in range(MAX_SUMMARY_DOMAINS + 1)]
    for domain in domains:
        _seed_domain(reader, domain)
    batch = await _builder(reader).build(CUSTOMER, domains)
    assert batch.domains_omitted == ("dom-5",)
    assert {s.domain_id for s in batch.summaries} == set(domains[:5])
    assert "dom-5" not in {call[1] for call in reader.calls}


@pytest.mark.asyncio
async def test_cache_hit_within_window_and_miss_after() -> None:
    reader = SpyReader()
    _seed_domain(reader, "dom-a")
    clock = Clock()
    builder = _builder(reader, clock)
    first = await builder.build(CUSTOMER, ["dom-a"])
    calls = len(reader.calls)
    clock.now = NOW + timedelta(seconds=SUMMARY_CACHE_SECONDS - 1)
    again = await builder.build(CUSTOMER, ["dom-a"])
    assert len(reader.calls) == calls
    assert again == first
    clock.now = NOW + timedelta(seconds=SUMMARY_CACHE_SECONDS + 1)
    await builder.build(CUSTOMER, ["dom-a"])
    assert len(reader.calls) == calls * 2


@pytest.mark.asyncio
async def test_customers_do_not_share_cache_entries() -> None:
    reader = SpyReader()
    _seed_domain(reader, "dom-a")
    _seed_domain(reader, "dom-a", customer="cust-2")
    builder = _builder(reader)
    await builder.build(CUSTOMER, ["dom-a"])
    before = len(reader.calls)
    await builder.build("cust-2", ["dom-a"])
    assert len(reader.calls) == before * 2
    assert {call[0] for call in reader.calls} == {CUSTOMER, "cust-2"}


@pytest.mark.asyncio
async def test_reader_truncation_propagates_and_is_cached() -> None:
    reader = SpyReader()
    reader.put(
        CUSTOMER,
        "dom-a",
        "subject",
        "hour",
        _result([_subject("dom-a", "alpha", "hour", "h1")], truncated=True),
    )
    builder = _builder(reader)
    assert (await builder.build(CUSTOMER, ["dom-a"])).truncated
    assert (await builder.build(CUSTOMER, ["dom-a"])).truncated


@pytest.mark.asyncio
async def test_ordering_is_deterministic_and_follows_input_order() -> None:
    reader = SpyReader()
    for domain in ("dom-b", "dom-a"):
        reader.put(
            CUSTOMER,
            domain,
            "subject",
            "hour",
            _result(
                [
                    _subject(domain, "zeta", "hour", f"{domain}-z"),
                    _subject(domain, "alpha", "hour", f"{domain}-a"),
                ]
            ),
        )
    first = await _builder(reader).build(CUSTOMER, ["dom-b", "dom-a", "dom-b"])
    second = await _builder(reader).build(CUSTOMER, ["dom-b", "dom-a"])
    assert first == second
    assert [(s.domain_id, s.subject) for s in first.summaries] == [
        ("dom-b", "agent:alpha"),
        ("dom-b", "agent:zeta"),
        ("dom-b", "domain"),
        ("dom-a", "agent:alpha"),
        ("dom-a", "agent:zeta"),
        ("dom-a", "domain"),
    ]
