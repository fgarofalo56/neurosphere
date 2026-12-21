"""Build the chargeback answer and the export body (PRP-134 item 2).

``customer_id`` and ``domain_id`` arrive from the derived scope and the authorized path, never from
a request value. Nothing in this module checks permissions: the route dependencies did, before any
of this ran.

By-agent table: the aggregates hold cost per currency and kind for the domain and per-agent
*usage* (events and tokens, hour grain, 14 days). There is no per-agent cost series, so the table
shows usage per agent and ``cost: null`` and says so; it is not a cost-center split.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from typing import Final

from neurosphere_core.aggregates import HOUR_RETENTION_DAYS, AggregateReader, AggregateWindow
from neurosphere_core.aggregates.models import SubjectPoint
from neurosphere_core.errors import InvalidSchemaError
from neurosphere_core.finops.chargeback import (
    CostCenterReport,
    Mode,
    build_cost_center_report,
)
from neurosphere_core.ledger import LedgerStore, TimeWindow

from neurosphere_api.finops.chargeback.models import AgentsTable, AgentUsageRow, ChargebackResponse

__all__ = ["AGENTS_BASIS", "DEFAULT_DAYS", "MAX_WINDOW_DAYS", "load_report", "load_response"]

MAX_WINDOW_DAYS: Final = 366
DEFAULT_DAYS: Final = 30
AGENTS_BASIS: Final = (
    "Usage per agent from the hourly aggregates, last 14 days of the window at most: event count "
    "and known token counts. Cost is not available per agent (the aggregates keep cost per "
    "currency and kind for the domain, not per agent), so it is not shown, and this table is not "
    "split by cost center. An agent with no recorded series is absent, not zero."
)
_AGENT_PREFIX: Final = "agent:"
_SERIES_CAP: Final = 50
_POINT_CAP: Final = 400


def resolve_window(start: date | None, end: date | None, today: date) -> TimeWindow:
    """Inclusive dates in, half-open UTC window out. Default: the last 30 days up to today."""
    last = end if end is not None else today
    first = start if start is not None else last - timedelta(days=DEFAULT_DAYS - 1)
    if first > last:
        raise InvalidSchemaError("from must not be after to", reason="invalid_window")
    if (last - first).days + 1 > MAX_WINDOW_DAYS:
        raise InvalidSchemaError(
            f"the window must be at most {MAX_WINDOW_DAYS} days", reason="invalid_window"
        )
    return TimeWindow(
        datetime.combine(first, time.min, tzinfo=UTC),
        datetime.combine(last + timedelta(days=1), time.min, tzinfo=UTC),
    )


async def load_report(
    store: LedgerStore,
    *,
    customer_id: str,
    domain_id: str,
    mode: Mode,
    currency: str,
    window: TimeWindow,
    today: date,
    max_entries: int,
) -> CostCenterReport:
    listed = await store.list_entries(customer_id, window)
    return build_cost_center_report(
        listed,
        customer_id=customer_id,
        domain_ids=frozenset({domain_id}),
        mode=mode,
        currency=currency,
        window=window,
        today=today,
        max_entries=max_entries,
    )


async def _agents(
    reader: AggregateReader | None, customer_id: str, domain_id: str, window: TimeWindow
) -> AgentsTable:
    end = window.end
    start = max(window.start, end - timedelta(days=HOUR_RETENTION_DAYS))

    def table(
        rows: list[AgentUsageRow], *, available: bool, reason: str | None, truncated: bool
    ) -> AgentsTable:
        return AgentsTable(
            available=available,
            reason=reason,  # type: ignore[arg-type]
            basis=AGENTS_BASIS,
            window_start=start,
            window_end=end,
            rows=rows,
            truncated=truncated,
        )

    if reader is None:
        return table([], available=False, reason="aggregates_unconfigured", truncated=False)
    try:
        result = await reader.query(
            customer_id,
            domain_id,
            "subject",
            "hour",
            AggregateWindow(start, end),
            max_series=_SERIES_CAP,
            max_points=_POINT_CAP,
        )
    except Exception:
        return table([], available=False, reason="aggregates_unavailable", truncated=False)
    rows: list[AgentUsageRow] = []
    for series in result.series:
        points = [
            p
            for p in series.points
            if isinstance(p, SubjectPoint)
            and p.subject_kind == "agent"
            and p.domain_id == domain_id
            and p.customer_id == customer_id
        ]
        if not series.key.startswith(_AGENT_PREFIX) or not points:
            continue
        inputs = [p.input_tokens for p in points if p.input_tokens is not None]
        outputs = [p.output_tokens for p in points if p.output_tokens is not None]
        rows.append(
            AgentUsageRow(
                agent_id=series.key[len(_AGENT_PREFIX) :],
                event_count=sum(p.event_count for p in points),
                input_tokens=sum(inputs) if inputs else None,
                output_tokens=sum(outputs) if outputs else None,
            )
        )
    rows.sort(key=lambda r: (-r.event_count, r.agent_id))
    return table(rows, available=True, reason=None, truncated=result.truncated)


async def load_response(
    store: LedgerStore,
    reader: AggregateReader | None,
    *,
    customer_id: str,
    domain_id: str,
    mode: Mode,
    currency: str,
    window: TimeWindow,
    now: datetime,
    max_entries: int,
) -> ChargebackResponse:
    report = await load_report(
        store,
        customer_id=customer_id,
        domain_id=domain_id,
        mode=mode,
        currency=currency,
        window=window,
        today=now.date(),
        max_entries=max_entries,
    )
    agents = await _agents(reader, customer_id, domain_id, window)
    return ChargebackResponse(
        **report.model_dump(), domain_id=domain_id, generated_at=now, agents=agents
    )
