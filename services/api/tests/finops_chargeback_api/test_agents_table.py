"""By-agent usage table (PRP-134 item 2): from the aggregates, not by cost center, cost null."""

from __future__ import annotations

from typing import Any

import pytest
from neurosphere_core.aggregates import AggregateStatus, AggregateWindow
from neurosphere_core.aggregates.models import AggregateSeries, QueryResult, SubjectPoint

from finops_chargeback_api.chargeback_api_support import (  # pyright: ignore[reportMissingImports]
    FINANCE,
    VIEWER,
    WINDOW_PARAMS,
    ChargebackWorld,
    build,
    cost_path,
)

AGENT_A = "commercial:contoso:foundry:agent:support-bot"
AGENT_OTLP = "commercial:contoso:otlp:agent:resolved-bot"


def _point(subject: str, hour: int, events: int, tokens: int | None, domain: str = FINANCE) -> Any:
    return SubjectPoint(
        id=f"{subject}-{hour}",
        customer_id="contoso",
        domain_id=domain,
        grain="hour",
        bucket_start=f"2026-11-30T{hour:02d}:00:00.000000Z",
        series_key=f"agent:{subject}",
        complete=True,
        subject_kind="agent",
        subject_key=f"agent:{subject}",
        event_count=events,
        missing_duration_count=0,
        unknown_outcome_count=0,
        input_tokens=tokens,
        output_tokens=tokens,
        tokens_known_count=0 if tokens is None else events,
    )


class _Reader:
    def __init__(self, series: list[AggregateSeries], *, fail: bool = False) -> None:
        self.series = series
        self.fail = fail
        self.calls: list[tuple[Any, ...]] = []

    async def query(
        self,
        customer_id: str,
        domain_id: str,
        metric: str,
        grain: str,
        window: AggregateWindow,
        *,
        max_series: int,
        max_points: int,
    ) -> QueryResult:
        self.calls.append((customer_id, domain_id, metric, grain, window))
        if self.fail:
            raise RuntimeError("boom")
        return QueryResult(series=tuple(self.series), truncated=False)

    async def status(self, customer_id: str) -> AggregateStatus | None:
        return None


@pytest.fixture
def cw() -> ChargebackWorld:
    return build()


def test_the_table_sums_usage_per_agent_and_leaves_cost_null(cw: ChargebackWorld) -> None:
    reader = _Reader(
        [
            AggregateSeries(
                key=f"agent:{AGENT_A}",
                points=(_point(AGENT_A, 1, 3, 10), _point(AGENT_A, 2, 4, 20)),
            ),
            AggregateSeries(key=f"agent:{AGENT_OTLP}", points=(_point(AGENT_OTLP, 3, 9, None),)),
            AggregateSeries(key="agent:empty", points=()),
        ]
    )
    cw.world.h.app.state.aggregate_reader = reader
    body = cw.get(VIEWER, cost_path(FINANCE), **WINDOW_PARAMS).json()
    table = body["agents"]
    assert table["available"] is True and "not available per agent" in table["basis"]
    rows = {r["agent_id"]: r for r in table["rows"]}
    assert set(rows) == {AGENT_A, AGENT_OTLP}  # the empty series is absent
    assert rows[AGENT_A]["event_count"] == 7
    assert rows[AGENT_A]["input_tokens"] == 30
    assert rows[AGENT_OTLP]["input_tokens"] is None  # unknown, not zero
    assert all(r["cost"] is None for r in table["rows"])
    # The reader is asked for this customer and this domain only, over the hour grain.
    assert reader.calls[0][:4] == ("contoso", FINANCE, "subject", "hour")


def test_points_of_another_domain_are_dropped(cw: ChargebackWorld) -> None:
    other = _point("ghost", 1, 50, 5, domain="commercial:contoso:catalog:domain:operations")
    cw.world.h.app.state.aggregate_reader = _Reader(
        [AggregateSeries(key="agent:ghost", points=(other,))]
    )
    body = cw.get(VIEWER, cost_path(FINANCE), **WINDOW_PARAMS).json()
    assert body["agents"]["rows"] == []


def test_a_failing_reader_degrades_only_the_table(cw: ChargebackWorld) -> None:
    cw.world.h.app.state.aggregate_reader = _Reader([], fail=True)
    response = cw.get(VIEWER, cost_path(FINANCE), **WINDOW_PARAMS)
    assert response.status_code == 200
    assert response.json()["agents"]["reason"] == "aggregates_unavailable"
