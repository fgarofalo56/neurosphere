"""Seats, usage metrics, degradation and credential behaviour (PRP-123 items 3 and 5)."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

import pytest
from neurosphere_connector_github_copilot import DESCRIPTOR, GitHubCopilotConnector
from neurosphere_connector_github_copilot.metrics import parse_report_file

from .gh_fakes import (
    DAYS,
    LINK,
    MARKERS,
    NOW,
    Recorder,
    broker,
    config,
    context,
    github_handler,
    seat,
)


def connector() -> GitHubCopilotConnector:
    return GitHubCopilotConnector(DESCRIPTOR.conformance_factory().manifest)


def by_feature(report: object) -> dict[tuple[str, str | None], float | None]:
    return {(m.metric, m.feature): m.value for m in report.metrics}  # type: ignore[attr-defined]


async def test_seats_become_counts_at_period_total_granularity() -> None:
    ctx, sink = context(Recorder(github_handler(usage_status=204)))
    result = await connector().collect(ctx)
    [report] = sink.reports
    assert report.granularity == "period_total"
    assert report.per_user_available is False
    values = by_feature(report)
    assert values[("seats_assigned", None)] == 3
    assert values[("seats_assigned", "plan-business")] == 2
    assert values[("seats_assigned", "plan-enterprise")] == 1
    assert values[("seats_assigned", "pending-cancellation")] == 1
    assert values[("seats_active", "last-activity-28d")] == 1  # the 2026-10 seat is stale
    assert result.reason == "usage_report_unavailable"  # 204 is "no report", not zero usage
    assert result.coverage is not None
    assert (result.coverage.expected_sources, result.coverage.answered_sources) == (3, 1)
    assert result.coverage.partial is True


async def test_usage_days_are_daily_and_skip_the_open_day() -> None:
    ctx, sink = context(Recorder(github_handler(seats=[seat(1)])))
    result = await connector().collect(ctx)
    daily = [r for r in sink.reports if r.granularity == "day"]
    assert [r.period_start.root[:10] for r in daily] == ["2026-12-17", "2026-12-18"]
    values = by_feature(daily[0])
    assert values[("active_users", "daily")] == 5
    assert values[("interactions", None)] == 40
    assert values[("interactions", "code-acceptance")] == 60
    assert result.watermark == datetime(2026, 12, 19, tzinfo=UTC)
    assert result.reason is None


async def test_the_watermark_skips_days_already_emitted() -> None:
    since = datetime(2026, 12, 18, 0, 0, tzinfo=UTC)
    ctx, sink = context(Recorder(github_handler(seats=[seat(1)])), since=since)
    await connector().collect(ctx)
    daily = [r for r in sink.reports if r.granularity == "day"]
    assert [r.period_start.root[:10] for r in daily] == ["2026-12-18"]


def test_a_missing_count_stays_unknown_not_zero() -> None:
    [record] = parse_report_file(b'{"day": "2026-12-17"}') or []
    assert record.daily_active_users is None


def test_ndjson_and_day_totals_both_parse() -> None:
    nd = b'{"day": "2026-12-16", "daily_active_users": 1}\n{"day": "2026-12-17"}\n'
    assert [r.day for r in parse_report_file(nd) or []] == ["2026-12-16", "2026-12-17"]
    assert parse_report_file(b"not json") is None
    assert parse_report_file(b'{"day_totals": [{"no_day": 1}]}') is None


async def test_a_truncated_seat_listing_emits_nothing() -> None:
    rows = [seat(n) for n in range(1, 4)]
    ctx, sink = context(Recorder(github_handler(seats=rows, total=250, usage_status=204)))
    result = await connector().collect(ctx)
    assert sink.reports == []
    assert result.reason == "seats_truncated"
    assert result.coverage is not None and result.coverage.answered_sources == 0


async def test_seats_page_through_a_full_listing() -> None:
    rows = [seat(n) for n in range(1, 151)]
    recorder = Recorder(github_handler(seats=rows, usage_status=204))
    ctx, sink = context(recorder)
    await connector().collect(ctx)
    pages = [r.url.params["page"] for r in recorder.requests if "billing/seats" in r.url.path]
    assert pages == ["1", "2"]
    assert by_feature(sink.reports[0])[("seats_assigned", None)] == 150


@pytest.mark.parametrize("status", [401, 403])
async def test_unauthorised_or_wrong_scope_is_credential_rejected_without_body(
    status: int, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    ctx, sink = context(Recorder(github_handler(seats_status=status, usage_status=status)))
    result = await connector().collect(ctx)
    assert result.reason == "credential_rejected"
    text = sink.dump() + result.model_dump_json() + caplog.text
    assert "SYNTHETIC" not in text
    assert sink.reports == []


async def test_a_429_stops_the_run_as_rate_limited() -> None:
    handler = github_handler(seats_status=429, headers={"Retry-After": "30"})
    ctx, _ = context(Recorder(handler))
    assert (await connector().collect(ctx)).reason == "rate_limited"


async def test_a_403_with_retry_after_is_rate_limited_not_a_credential_problem() -> None:
    handler = github_handler(seats_status=403, headers={"Retry-After": "30"})
    ctx, _ = context(Recorder(handler))
    assert (await connector().collect(ctx)).reason == "rate_limited"


async def test_a_404_is_reported_by_name() -> None:
    ctx, _ = context(Recorder(github_handler(seats_status=404, usage_status=404)))
    assert (await connector().collect(ctx)).reason == "github_not_found"


@pytest.mark.parametrize(
    "link",
    [
        "http://objects.githubusercontent.com/x",
        "https://evil.example.test/x",
        "https://objects.githubusercontent.com.evil.test/x",
        "https://user:pw@objects.githubusercontent.com/x",
        "https://objects.githubusercontent.com:8443/x",
        "https://notgithubusercontent.com/x",
    ],
)
async def test_a_download_link_off_the_github_domain_is_never_fetched(link: str) -> None:
    recorder = Recorder(github_handler(seats=[seat(1)], links=[link]))
    ctx, sink = context(recorder)
    result = await connector().collect(ctx)
    assert result.reason == "download_link_host_rejected"
    assert {r.url.host for r in recorder.requests} == {"api.github.com"}
    assert all(r.granularity != "day" for r in sink.reports)


async def test_the_bearer_token_goes_only_to_the_api_host() -> None:
    recorder = Recorder(github_handler(seats=[seat(1)]))
    ctx, _ = context(recorder)
    await connector().collect(ctx)
    for request in recorder.requests:
        has_auth = "authorization" in request.headers
        assert has_auth == (request.url.host == "api.github.com")
    assert LINK.split("/")[2] in recorder.hosts


async def test_an_unreadable_report_file_is_a_reason_not_a_zero() -> None:
    recorder = Recorder(github_handler(seats=[seat(1)], file_body=b"<html>"))
    ctx, sink = context(recorder)
    result = await connector().collect(ctx)
    assert result.reason == "usage_report_unreadable"
    assert [r for r in sink.reports if r.granularity == "day"] == []


async def test_only_get_requests_are_made() -> None:
    recorder = Recorder(github_handler())
    ctx, _ = context(recorder)
    await connector().collect(ctx)
    assert {r.method for r in recorder.requests} == {"GET"}
    assert all(
        "/copilot/billing/seats" in r.url.path
        or "metrics" in r.url.path
        or r.url.host != "api.github.com"
        for r in recorder.requests
    )


async def test_no_content_login_or_email_reaches_a_sink_the_result_or_a_log(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    ctx, sink = context(Recorder(github_handler()))
    result = await connector().collect(ctx)
    assert len(sink.reports) == 3
    text = sink.dump() + result.model_dump_json() + caplog.text
    for marker in MARKERS:
        assert marker not in text
    assert "Bearer" not in text and "@" not in text


async def test_assignee_ids_pass_through_pseudonymize_first() -> None:
    seen: list[str] = []
    ctx, sink = context(Recorder(github_handler(usage_status=204)))
    object.__setattr__(ctx, "pseudonymize", lambda u: seen.append(u) or f"psn-{u}")
    await connector().collect(ctx)
    assert sorted(seen) == ["1001", "1002", "1003"]
    assert "100" not in sink.dump().replace("1000", "")  # no raw id leaks into the output


async def test_missing_credential_makes_no_request() -> None:
    recorder = Recorder(github_handler())
    ctx, sink = context(recorder, credentials=broker(present=False))
    assert (await connector().collect(ctx)).reason == "connector_credential_unavailable"
    assert recorder.requests == [] and sink.reports == []
    assert NOW.year == 2026 and DAYS


@pytest.mark.parametrize(
    ("kwargs", "reason"),
    [
        ({"settings": {}}, "connector_settings_invalid"),
        ({"settings": {"organization": "bad/org"}}, "connector_settings_invalid"),
        ({"settings": {"organization": "-bad"}}, "connector_settings_invalid"),
        ({"credential": {}}, "connector_credential_unavailable"),
        ({"cloud": "government"}, "connector_cloud_unsupported"),
    ],
)
async def test_bad_config_makes_no_request(kwargs: dict[str, object], reason: str) -> None:
    recorder = Recorder(github_handler())
    # Every case builds a config: none may be skipped, the Government one least of all.
    ctx, sink = context(recorder, cfg=config(**kwargs))  # type: ignore[arg-type]
    assert (await connector().collect(ctx)).reason == reason
    assert recorder.requests == [] and sink.reports == []


async def test_a_failed_usage_read_does_not_advance_the_watermark() -> None:
    ctx, _ = context(Recorder(github_handler(usage_status=500)), since=NOW - timedelta(days=3))
    result = await connector().collect(ctx)
    assert result.reason == "github_vendor_error"
    assert result.watermark is None and result.freshness.watermark is None
