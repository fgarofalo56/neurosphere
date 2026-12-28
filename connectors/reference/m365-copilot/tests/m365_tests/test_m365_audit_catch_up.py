"""The audit watermark over many runs: over-cap hours must not starve the quiet ones (#600)."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from neurosphere_connector import RunResult
from neurosphere_connector_m365_copilot import DESCRIPTOR, M365CopilotConnector
from neurosphere_connector_m365_copilot.audit import MAX_BLOBS_PER_WINDOW

from .m365_fakes import ROOT, TENANT, Recorder, UsageSink, config, context

HOUR = timedelta(hours=1)
START = datetime(2026, 12, 1, tzinfo=UTC)
QUIET_BLOBS = 4
_STAMP = "%Y-%m-%dT%H:%M:%S"
_ID = "%Y%m%dt%H%M"


def _utc(text: str) -> datetime:
    return datetime.strptime(text, _STAMP).replace(tzinfo=UTC)


@dataclass
class Tenant:
    """A tenant whose hours hold evenly spread blobs of one interaction each."""

    counts: dict[datetime, int]
    fail_slices: int | None = None  # status of the listing of any window shorter than an hour
    lists: list[tuple[datetime, datetime]] = field(default_factory=list)
    blob_reads: Counter[str] = field(default_factory=Counter)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if not request.url.path.endswith("/subscriptions/content"):
            self.blob_reads[str(request.url)] += 1
            record = {
                "Operation": "CopilotInteraction",
                "RecordType": 261,
                "Workload": "Copilot",
                "UserId": "person-1",
                "CopilotEventData": {"AppHost": "Word"},
            }
            return httpx.Response(200, json=[record])
        low = _utc(request.url.params["startTime"])
        high = _utc(request.url.params["endTime"])
        self.lists.append((low, high))
        if self.fail_slices is not None and high - low < HOUR:
            return httpx.Response(self.fail_slices, json={})
        hour = low.replace(minute=0)
        total = self.counts.get(hour, 0)
        listing = [
            {"contentUri": f"{ROOT}/audit/{hour:%Y%m%d%H}-{i}"}
            for i in range(total)
            if low <= hour + HOUR * i / total < high
        ]
        return httpx.Response(200, json=listing)


@dataclass
class History:
    results: list[tuple[datetime | None, datetime, RunResult]] = field(default_factory=list)
    sink: UsageSink = field(default_factory=UsageSink)
    most_requests: int = 0

    @property
    def watermark(self) -> datetime | None:
        return self.results[-1][0] if self.results else None


async def _simulate(
    tenant: Tenant, *, runs: int, since: datetime, every: timedelta = timedelta(hours=6)
) -> History:
    history = History()
    connector = M365CopilotConnector(DESCRIPTOR.conformance_factory().manifest)
    cfg = config(settings={"tenant_id": TENANT, "usage_enabled": False})
    resume, now = since, START
    for n in range(1, runs + 1):
        now = START + every * n + timedelta(minutes=5)
        recorder = Recorder(tenant)
        ctx, _ = context(recorder, sink=history.sink, cfg=cfg, since=resume)
        result = await connector.collect(replace(ctx, clock=lambda now=now: now))
        history.results.append((resume, now, result))
        history.most_requests = max(history.most_requests, len(recorder.requests))
        resume = result.watermark or resume
    history.results.append((resume, now, RunResult()))
    return history


def _reported(sink: UsageSink) -> dict[str, float | None]:
    out: dict[str, float | None] = {}
    for report in sink.reports:
        assert report.report_id.root not in out, "an hour was reported twice"
        values = [m.value for m in report.metrics if m.metric == "interactions" and not m.feature]
        assert len(values) == 1
        out[report.report_id.root] = values[0]
    return out


def _report_id(hour: datetime) -> str:
    return f"m365-audit-{hour:{_ID}}-{hour + HOUR:{_ID}}"


def _recorded_truncated(history: History, hour: datetime) -> bool:
    """The run that moved the watermark over ``hour`` said that it left a truncated window."""
    return any(
        since is not None
        and result.watermark is not None
        and since <= hour < result.watermark
        and result.reason == "audit_window_truncated"
        for since, _now, result in history.results
    )


async def test_busy_hours_do_not_hold_back_the_watermark_or_the_quiet_hours() -> None:
    """80 runs 6 hours apart; 10 hours a day are over the cap, at 60 or 100 blobs."""
    runs = 80
    hours = [START + HOUR * n for n in range(runs * 6)]
    busy = {h: 60 if h.hour % 2 else 100 for h in hours if 8 <= h.hour < 18}
    tenant = Tenant({h: busy.get(h, QUIET_BLOBS) for h in hours})

    history = await _simulate(tenant, runs=runs, since=START)

    reported = _reported(history.sink)
    quiet = [h for h in hours if h not in busy]
    assert (len(quiet), len(busy)) == (280, 200)
    missing = [h for h in quiet if reported.get(_report_id(h)) != QUIET_BLOBS]
    assert len(missing) == 0
    assert history.watermark == hours[-1] + HOUR  # no lag at the end
    for hour, blobs in busy.items():
        found = reported.get(_report_id(hour))
        # Whole (every blob counted once) or a recorded gap, never part of an hour.
        assert found == blobs if found is not None else _recorded_truncated(history, hour)
    assert any(_report_id(h) in reported for h in busy)
    assert max(tenant.blob_reads.values()) == 1
    assert history.most_requests <= 120


async def test_hours_the_first_read_needs_are_never_given_to_a_split() -> None:
    """A split gets only what is left once the run has reached the present."""
    hours = [START + HOUR * n for n in range(6)]
    counts = dict.fromkeys(hours, 21)
    counts[hours[0]] = 60
    tenant = Tenant(counts)
    history = await _simulate(tenant, runs=1, since=START)
    reported = _reported(history.sink)
    assert set(reported) == {_report_id(h) for h in hours[1:]}
    assert history.watermark == hours[-1] + HOUR
    assert _recorded_truncated(history, hours[0])


async def test_the_split_budget_is_smaller_than_the_run_budget() -> None:
    from neurosphere_connector_m365_copilot.connector import (
        MAX_REQUESTS_PER_RUN,
        MAX_SPLIT_REQUESTS_PER_RUN,
    )

    assert MAX_SPLIT_REQUESTS_PER_RUN < MAX_REQUESTS_PER_RUN
    hours = [START + HOUR * n for n in range(6)]
    tenant = Tenant(dict.fromkeys(hours, MAX_BLOBS_PER_WINDOW + 1))
    history = await _simulate(tenant, runs=1, since=START)
    whole = set(_reported(history.sink))
    assert whole  # the first hour fits
    assert history.most_requests - len(hours) <= MAX_SPLIT_REQUESTS_PER_RUN
    assert all(_report_id(h) in whole or _recorded_truncated(history, h) for h in hours)
    assert history.watermark == hours[-1] + HOUR


async def test_split_slices_touch_and_do_not_overlap() -> None:
    tenant = Tenant({START: 60})
    await _simulate(tenant, runs=1, since=START)
    half = START + HOUR / 2
    slices = [w for w in tenant.lists if w[1] - w[0] < HOUR]
    assert slices == [(START, half), (half, START + HOUR)]


@pytest.mark.parametrize("status", [500, 429, 403])
async def test_a_failed_slice_is_a_recorded_gap_and_the_run_keeps_its_place(status: int) -> None:
    hours = [START + HOUR * n for n in range(6)]
    counts = dict.fromkeys(hours, QUIET_BLOBS)
    counts[hours[2]] = 60
    history = await _simulate(Tenant(counts, fail_slices=status), runs=1, since=START)
    assert set(_reported(history.sink)) == {_report_id(h) for h in hours if h != hours[2]}
    assert history.watermark == hours[-1] + HOUR
    assert _recorded_truncated(history, hours[2])


async def test_a_resume_point_past_the_lookback_reports_a_retention_gap() -> None:
    tenant = Tenant({})
    history = await _simulate(tenant, runs=1, since=START - timedelta(days=9))
    _since, now, result = history.results[0]
    assert result.reason == "retention_gap"
    assert tenant.lists[0][0] == now.replace(minute=0) - timedelta(days=6)
    # Inside the lookback there is nothing to report.
    recent = await _simulate(Tenant({}), runs=1, since=START - timedelta(days=5))
    assert recent.results[0][2].reason is None


async def test_a_read_error_before_any_progress_wins_over_the_gap_it_will_repeat() -> None:
    connector = M365CopilotConnector(DESCRIPTOR.conformance_factory().manifest)
    cfg = config(settings={"tenant_id": TENANT, "usage_enabled": False})
    recorder = Recorder(lambda _r: httpx.Response(403, json={}))
    ctx, _ = context(recorder, cfg=cfg, since=START)  # the fake clock is 18 days later
    result = await connector.collect(ctx)
    assert (result.reason, result.watermark) == ("m365_consent_missing", None)


async def test_a_gap_and_a_truncated_hour_in_one_run_are_both_recorded(
    caplog: pytest.LogCaptureFixture,
) -> None:
    first = START + timedelta(hours=6) - timedelta(days=6)
    tenant = Tenant({first: 5 * MAX_BLOBS_PER_WINDOW})
    history = await _simulate(tenant, runs=1, since=START - timedelta(days=9))
    assert history.results[0][2].reason == "retention_gap"
    logged = [getattr(r, "reasons", None) for r in caplog.records]
    assert ["retention_gap", "audit_window_truncated"] in logged


async def test_a_run_that_stops_early_still_reports_the_gap_it_passed() -> None:
    hours = [START + HOUR * n for n in range(6)]
    counts = dict.fromkeys(hours, MAX_BLOBS_PER_WINDOW)
    counts[hours[0]] = 5 * MAX_BLOBS_PER_WINDOW
    history = await _simulate(Tenant(counts), runs=1, since=START)
    assert history.watermark == hours[3]  # the budget pays for two full hours after the gap
    assert _recorded_truncated(history, hours[0])
