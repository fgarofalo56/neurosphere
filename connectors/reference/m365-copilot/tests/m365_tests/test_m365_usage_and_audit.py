"""Usage aggregates (PRP-122 item 3) and audit interaction metadata (item 4)."""

from __future__ import annotations

from collections.abc import Mapping

import httpx
import pytest
from neurosphere_connector_m365_copilot import DESCRIPTOR, M365CopilotConnector
from neurosphere_connector_m365_copilot.audit import MAX_BLOBS_PER_WINDOW
from neurosphere_connector_m365_copilot.connector import MAX_WINDOWS_PER_RUN
from neurosphere_connector_m365_copilot.hosts import usage_url
from neurosphere_contracts.estate.v1.usage_report import UsageReport

from .m365_fakes import (
    AUDIT_BLOB,
    NOW,
    SINCE,
    Recorder,
    blob_uri,
    config,
    context,
    tenant_handler,
)


def connector() -> M365CopilotConnector:
    return M365CopilotConnector(DESCRIPTOR.conformance_factory().manifest)


def metric(report: UsageReport, name: str, feature: str | None = None):  # type: ignore[no-untyped-def]
    found = [m for m in report.metrics if m.metric == name and m.feature == feature]
    assert len(found) == 1
    return found[0]


def only(reports: list[UsageReport], prefix: str) -> UsageReport:
    found = [r for r in reports if r.report_id.root.startswith(prefix)]
    assert len(found) == 1
    return found[0]


USAGE_ONLY = {"audit_enabled": False}
AUDIT_ONLY = {"usage_enabled": False}


def cfg(extra: Mapping[str, object]):  # type: ignore[no-untyped-def]
    from .m365_fakes import TENANT

    return config(settings={"tenant_id": TENANT, **extra})  # type: ignore[arg-type]


async def test_usage_emits_aggregates_with_unknown_as_null() -> None:
    ctx, sink = context(Recorder(tenant_handler()), cfg=cfg(USAGE_ONLY))
    result = await connector().collect(ctx)
    assert result.reason is None
    report = only(sink.reports, "m365-usage-d28-")
    assert report.report_id.root == "m365-usage-d28-20261217"
    assert report.granularity == "period_total"
    assert report.source_system == "m365_copilot"
    assert report.domain_id.root == "commercial:acme:neurosphere:domain:d1"
    assert report.period_end.root == "2026-12-17T23:59:59Z"
    assert metric(report, "seats_assigned").value is None
    assert metric(report, "active_users").value == 2
    assert metric(report, "active_users", "copilot-chat").value == 1
    assert metric(report, "active_users", "word").value == 1
    assert metric(report, "active_users", "teams").value == 0  # measured: column present
    assert metric(report, "interactions").value == 10
    assert result.coverage.expected_sources == 3
    assert result.coverage.answered_sources == 1
    assert result.coverage.partial is True


async def test_missing_prompts_column_gives_null_interactions() -> None:
    lines = b"Report Refresh Date,Last Activity Date,Report Period\n2026-12-17,2026-12-16,28\n"
    ctx, sink = context(Recorder(tenant_handler(usage=lines)), cfg=cfg(USAGE_ONLY))
    await connector().collect(ctx)
    assert metric(sink.reports[0], "interactions").value is None
    assert metric(sink.reports[0], "active_users").value == 1


@pytest.mark.parametrize(
    ("status", "reason"),
    [(403, "m365_consent_missing"), (401, "m365_consent_missing"), (500, "m365_vendor_error")],
)
async def test_usage_failures_are_reason_codes_and_write_nothing(status: int, reason: str) -> None:
    ctx, sink = context(Recorder(tenant_handler(usage_status=status)), cfg=cfg(USAGE_ONLY))
    result = await connector().collect(ctx)
    assert (result.reason, sink.reports) == (reason, [])
    assert result.coverage.answered_sources == 0


@pytest.mark.parametrize("body", [b"", b"not,a,usage\nreport,at,all\n", b"\xff\xfe\x00"])
async def test_an_unreadable_report_emits_nothing(body: bytes) -> None:
    ctx, sink = context(Recorder(tenant_handler(usage=body)), cfg=cfg(USAGE_ONLY))
    result = await connector().collect(ctx)
    assert (result.reason, sink.reports) == ("usage_report_unreadable", [])


async def test_a_report_for_another_period_is_not_trusted() -> None:
    body = b"Report Refresh Date,Last Activity Date,Report Period\n2026-12-17,2026-12-16,7\n"
    ctx, sink = context(Recorder(tenant_handler(usage=body)), cfg=cfg(USAGE_ONLY))
    assert (await connector().collect(ctx)).reason == "usage_report_unreadable"
    assert sink.reports == []


async def test_rate_limit_stops_the_run_with_a_code() -> None:
    ctx, sink = context(Recorder(tenant_handler(usage_status=429)), cfg=cfg(USAGE_ONLY))
    result = await connector().collect(ctx)
    assert (result.reason, sink.reports) == ("rate_limited", [])


async def test_audit_windows_become_count_reports_and_advance_the_watermark() -> None:
    recorder = Recorder(tenant_handler())
    ctx, sink = context(recorder, cfg=cfg(AUDIT_ONLY))
    result = await connector().collect(ctx)
    assert result.reason is None
    # Windows 08-09 (one blob) and 09-10 (no blob: nothing measured, nothing emitted).
    assert [r.report_id.root for r in sink.reports] == ["m365-audit-20261219t0800-20261219t0900"]
    report = sink.reports[0]
    assert metric(report, "interactions").value == 3
    assert metric(report, "interactions", "app-word").value == 1
    assert metric(report, "interactions", "app-teams").value == 1
    assert metric(report, "interactions", "app-other").value == 1
    assert metric(report, "interactions", "agents").value == 1
    assert metric(report, "active_users").value == 2
    assert result.watermark == NOW.replace(minute=0)
    assert result.freshness.lag_ms is None
    assert recorder.hosts == {"manage.office.com"}


async def test_the_audit_start_is_inclusive_and_windows_do_not_overlap() -> None:
    recorder = Recorder(tenant_handler())
    ctx, _ = context(recorder, cfg=cfg(AUDIT_ONLY))
    await connector().collect(ctx)
    lists = [r.url.params for r in recorder.requests if r.url.path.endswith("/content")]
    assert [(p["startTime"], p["endTime"]) for p in lists] == [
        ("2026-12-19T08:00:00", "2026-12-19T09:00:00"),
        ("2026-12-19T09:00:00", "2026-12-19T10:00:00"),
    ]
    assert all(p["contentType"] == "Audit.General" for p in lists)


async def test_first_run_reads_at_most_a_day_of_windows() -> None:
    recorder = Recorder(tenant_handler(blobs={}))
    ctx, sink = context(recorder, cfg=cfg(AUDIT_ONLY), since=None)
    result = await connector().collect(ctx)
    listing = [r for r in recorder.requests if r.url.path.endswith("/content")]
    assert len(listing) == MAX_WINDOWS_PER_RUN
    assert sink.reports == []  # nothing measured
    assert result.watermark == NOW.replace(minute=0)


async def test_a_run_that_is_not_caught_up_moves_the_watermark_only_as_far_as_it_read() -> None:
    recorder = Recorder(tenant_handler(blobs={}))
    ctx, _ = context(recorder, cfg=cfg(AUDIT_ONLY), since=SINCE.replace(day=14))
    result = await connector().collect(ctx)
    assert result.watermark is not None and result.watermark < NOW.replace(minute=0)


@pytest.mark.parametrize(
    ("code", "reason"),
    [
        ("AF20022", "audit_subscription_missing"),
        ("AF20023", "audit_subscription_disabled"),
        ("AF50000", "m365_vendor_error"),
    ],
)
async def test_audit_errors_stop_without_advancing(code: str, reason: str) -> None:
    ctx, sink = context(
        Recorder(tenant_handler(list_status=400, list_error_code=code)), cfg=cfg(AUDIT_ONLY)
    )
    result = await connector().collect(ctx)
    assert (result.reason, result.watermark, sink.reports) == (reason, None, [])


async def test_a_window_over_the_blob_cap_is_a_recorded_gap_not_a_partial_report() -> None:
    handler = tenant_handler(blobs={}, extra_blobs=MAX_BLOBS_PER_WINDOW + 1)
    ctx, sink = context(Recorder(handler), cfg=cfg(AUDIT_ONLY))
    result = await connector().collect(ctx)
    assert result.reason == "audit_window_truncated"
    assert sink.reports == []
    assert result.watermark == NOW.replace(minute=0)


async def test_a_blob_uri_on_another_host_is_never_fetched() -> None:
    recorder = Recorder(tenant_handler(blobs={}, extra_uri="https://evil.example.test/x"))
    ctx, sink = context(recorder, cfg=cfg(AUDIT_ONLY))
    result = await connector().collect(ctx)
    assert "evil.example.test" not in recorder.hosts
    assert result.reason == "audit_window_truncated"
    assert sink.reports == []


async def test_the_request_budget_stops_the_run_without_a_partial_window() -> None:
    from neurosphere_connector_m365_copilot.connector import MAX_REQUESTS_PER_RUN

    recorder = Recorder(tenant_handler(blobs={}))
    ctx, _ = context(recorder, cfg=cfg(AUDIT_ONLY), since=SINCE.replace(day=14))
    result = await connector().collect(ctx)
    assert len(recorder.requests) <= MAX_REQUESTS_PER_RUN
    assert result.watermark is not None


async def test_the_fixture_has_a_non_copilot_record_that_is_not_counted() -> None:
    assert any(r["Operation"] == "FileAccessed" for r in AUDIT_BLOB)
    ctx, sink = context(Recorder(tenant_handler()), cfg=cfg(AUDIT_ONLY))
    await connector().collect(ctx)
    assert metric(sink.reports[0], "interactions").value == 3


@pytest.mark.parametrize("period", ["D7", "D28", "D90", "D180"])
def test_the_usage_url_quotes_the_period(period: str) -> None:
    assert usage_url(period) == (
        "https://graph.microsoft.com/v1.0/copilot/reports/"
        f"getMicrosoft365CopilotUsageUserDetail(period='{period}')"
    )


@pytest.mark.parametrize("period", ["D30", "ALL", "d28", "D28')/x", ""])
def test_a_period_outside_the_allowlist_builds_no_url(period: str) -> None:
    with pytest.raises(ValueError, match="unsupported usage period"):
        usage_url(period)


async def test_the_connector_requests_exactly_the_quoted_address() -> None:
    recorder = Recorder(tenant_handler())
    ctx, _ = context(recorder, cfg=cfg(USAGE_ONLY))
    await connector().collect(ctx)
    assert [str(r.url) for r in recorder.requests] == [usage_url("D28")]


async def test_a_window_over_the_blob_cap_is_split_and_reported_whole() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/content"):
            start, end = request.url.params["startTime"], request.url.params["endTime"]
            if not start.startswith("2026-12-19T08"):
                return httpx.Response(200, json=[])
            whole_hour = end.startswith("2026-12-19T09")
            count = MAX_BLOBS_PER_WINDOW + 1 if whole_hour and start.endswith("08:00:00") else 1
            stamp = start[-8:].replace(":", "")
            uris = [f"{blob_uri(i)}-{stamp}" for i in range(count)]
            return httpx.Response(200, json=[{"contentUri": u} for u in uris])
        return httpx.Response(200, json=AUDIT_BLOB)

    ctx, sink = context(Recorder(handle), cfg=cfg(AUDIT_ONLY))
    result = await connector().collect(ctx)
    assert result.reason is None
    assert [r.report_id.root for r in sink.reports] == ["m365-audit-20261219t0800-20261219t0900"]
    assert metric(sink.reports[0], "interactions").value == 6  # both halves
    assert metric(sink.reports[0], "active_users").value == 2  # the same people, counted once
    assert result.watermark == NOW.replace(minute=0)
