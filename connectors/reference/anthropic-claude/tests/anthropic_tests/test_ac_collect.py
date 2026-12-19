"""Collection: usage, cost, Claude Code, compliance counts, degradation, credential and cloud
(PRP-125 items 3, 4 and 6)."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from neurosphere_connector_anthropic_claude import DESCRIPTOR
from neurosphere_connector_anthropic_claude.connector import AnthropicClaudeConnector
from neurosphere_contracts.estate.v1.usage_report import UsageReport

from .ac_fakes import (
    DAYS,
    FAKE_KEY,
    MARKERS,
    NOW,
    Recorder,
    Vendor,
    broker,
    code_record,
    config,
    context,
    cost_row,
    usage_row,
)


def _connector() -> AnthropicClaudeConnector:
    connector = DESCRIPTOR.conformance_factory()
    assert isinstance(connector, AnthropicClaudeConnector)
    return connector


def _values(report: UsageReport, metric: str) -> dict[str | None, float | None]:
    return {m.feature: m.value for m in report.metrics if m.metric == metric}


async def test_a_full_run_emits_daily_usage_cost_and_claude_code_and_drafts() -> None:
    vendor = Vendor()
    recorder = Recorder(vendor)
    ctx, usage, inventory = context(recorder)
    result = await _connector().collect(ctx)

    assert result.reason is None
    assert recorder.hosts == {"api.anthropic.com"}
    assert len(usage.by_signal("usage")) == len(DAYS)
    assert len(usage.by_signal("cost")) == len(DAYS)
    assert len(usage.by_signal("claude-code")) == len(DAYS)
    assert usage.by_signal("activity") == []  # compliance is opt-in
    assert {k for k, _, _ in inventory.created} == {"service", "workload_identity"}
    assert result.coverage is not None and result.coverage.partial is True
    assert result.coverage.answered_sources == 4
    assert result.watermark == datetime(2026, 12, 19, tzinfo=UTC)

    day = usage.by_signal("usage")[0]
    assert day.granularity == "day"
    assert (day.period_start.root, day.period_end.root) == (
        "2026-12-12T00:00:00Z",
        "2026-12-13T00:00:00Z",
    )
    tokens = _values(day, "tokens")
    assert tokens["claude-opus-5-5"] == 1000.0
    assert tokens["unattributed"] == 1000.0
    assert tokens[None] == 2000.0
    assert _values(day, "interactions")[None] == 20.0

    cost = usage.by_signal("cost")[0]
    assert _values(cost, "cost")[None] == pytest.approx(123.45)
    assert {m.currency for m in cost.metrics} == {"USD"}


async def test_every_request_sends_the_documented_headers_and_never_groups_by_actor() -> None:
    recorder = Recorder(Vendor())
    ctx, _, _ = context(recorder)
    await _connector().collect(ctx)
    for request in recorder.requests:
        assert request.method == "GET"
        assert request.headers["anthropic-version"] == "2026-10-21"
        assert request.headers["x-api-key"] == FAKE_KEY
        assert "authorization" not in request.headers
        assert "actor" not in request.url.params.get_list("group_by[]")
        if "/analytics/" in request.url.path:
            assert request.headers["anthropic-beta"] == "analytics-usage-cost-2026-08-24"
            assert request.url.params.get_list("group_by[]") == ["model"]
            assert request.url.params["time_bucket_width"] == "1d"
        else:
            assert "anthropic-beta" not in request.headers


async def test_unknown_counts_stay_null_and_never_zero() -> None:
    vendor = Vendor(usage=[usage_row(DAYS[0], "claude-opus-5-5", total=None)])
    ctx, usage, _ = context(Recorder(vendor))
    await _connector().collect(ctx)
    (day,) = usage.by_signal("usage")
    tokens = _values(day, "tokens")
    assert tokens["claude-opus-5-5"] is None
    assert tokens[None] is None
    assert _values(day, "interactions")["claude-opus-5-5"] == 10.0


async def test_days_without_rows_get_no_report_and_no_zero() -> None:
    vendor = Vendor(usage=[usage_row(DAYS[2], "claude-opus-5-5")], cost=[])
    ctx, usage, _ = context(Recorder(vendor))
    result = await _connector().collect(ctx)
    assert [r.period_start.root for r in usage.by_signal("usage")] == ["2026-12-14T00:00:00Z"]
    assert usage.by_signal("cost") == []
    assert result.reason is None


async def test_a_null_refresh_watermark_is_unknown_not_zero() -> None:
    ctx, usage, _ = context(Recorder(Vendor(refreshed=None)))
    result = await _connector().collect(ctx)
    assert usage.by_signal("usage") == [] and usage.by_signal("cost") == []
    assert result.reason == "analytics_not_refreshed"
    assert result.watermark is None  # never advanced past days that were not read


async def test_days_after_data_refreshed_at_are_left_for_the_next_run() -> None:
    ctx, usage, _ = context(Recorder(Vendor(refreshed="2026-12-16T09:00:00Z")))
    result = await _connector().collect(ctx)
    starts = sorted(r.period_start.root for r in usage.by_signal("usage"))
    assert starts[-1] == "2026-12-15T00:00:00Z"
    assert result.watermark == datetime(2026, 12, 16, tzinfo=UTC)


async def test_a_truncated_or_unreadable_page_emits_nothing_for_the_signal() -> None:
    vendor = Vendor(cost=[cost_row(DAYS[0], "claude-opus-5-5", amount="not-a-number")])
    ctx, usage, _ = context(Recorder(vendor))
    result = await _connector().collect(ctx)
    assert usage.by_signal("cost") == []
    assert result.reason == "analytics_unreadable"
    assert result.watermark is None

    paged = Vendor(page_size=1)
    paged.usage = [usage_row(d, f"claude-model-{i}") for d in DAYS for i in range(4)]
    ctx, usage, _ = context(Recorder(paged))
    result = await _connector().collect(ctx)
    assert usage.by_signal("usage") == []
    assert result.reason == "analytics_truncated"


async def test_paging_follows_next_page_until_has_more_is_false() -> None:
    vendor = Vendor(page_size=5)
    ctx, usage, _ = context(Recorder(vendor))
    result = await _connector().collect(ctx)
    assert result.reason is None
    assert len(usage.by_signal("usage")) == len(DAYS)


async def test_claude_code_is_aggregated_to_organization_counts_with_no_identity() -> None:
    ctx, usage, _ = context(Recorder(Vendor()))
    await _connector().collect(ctx)
    day = usage.by_signal("claude-code")[0]
    assert day.source_system == "claude_code"
    assert _values(day, "active_users")[None] == 2.0  # one user and one API key, pseudonymized
    assert _values(day, "interactions")["sessions"] == 10.0
    assert _values(day, "lines_accepted")["lines-added"] == 200.0
    assert _values(day, "suggestions_accepted")["edit-tool"] == 90.0
    assert _values(day, "suggestions_shown")["edit-tool"] == 100.0
    assert _values(day, "tokens")["claude-opus-5-5"] == 3000.0
    assert _values(day, "cost")[None] == pytest.approx(2.26)
    assert day.per_user_available is True


async def test_claude_code_waits_for_the_one_hour_delay_and_skips_empty_days() -> None:
    vendor = Vendor(code={DAYS[-1]: [code_record(DAYS[-1])]})
    early = datetime(2026, 12, 19, 0, 30, tzinfo=UTC)
    recorder = Recorder(vendor)
    ctx, usage, _ = context(recorder, now=early)
    await _connector().collect(ctx)
    asked = [r.url.params["starting_at"] for r in recorder.requests if "claude_code" in str(r.url)]
    assert DAYS[-1] not in asked  # 2026-12-18 ended less than an hour ago
    assert usage.by_signal("claude-code") == []  # earlier days had no records: unknown


async def test_claude_code_unknown_sessions_stay_null() -> None:
    vendor = Vendor(code={DAYS[0]: [code_record(DAYS[0], sessions=None)]})
    ctx, usage, _ = context(Recorder(vendor))
    await _connector().collect(ctx)
    (day,) = usage.by_signal("claude-code")
    assert _values(day, "interactions")["sessions"] is None


async def test_compliance_counts_are_opt_in_and_by_type_only() -> None:
    cfg = config(settings={"compliance_enabled": True})
    recorder = Recorder(Vendor())
    ctx, usage, _ = context(recorder, cfg=cfg)
    result = await _connector().collect(ctx)
    assert result.reason is None
    assert result.coverage is not None and result.coverage.answered_sources == 5
    day = usage.by_signal("activity")[0]
    counts = _values(day, "interactions")
    assert counts["activity"] == 4.0
    assert counts["activity.claude_chat_created"] == 3.0
    assert counts["activity.claude_file_uploaded"] == 1.0
    assert _values(day, "active_users")["activity"] == 1.0
    feed = [r for r in recorder.requests if r.url.path == "/v1/compliance/activities"]
    assert feed and all(r.url.params["created_at.gte"].endswith("T00:00:00Z") for r in feed)


@pytest.mark.parametrize("status", [401, 403])
async def test_a_rejected_credential_is_a_reason_code_with_no_body_text(
    status: int, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    paths = {
        "/v1/organizations/analytics/usage": status,
        "/v1/organizations/analytics/cost": status,
        "/v1/organizations/workspaces": status,
        "/v1/organizations/usage_report/claude_code": status,
    }
    ctx, usage, inventory = context(Recorder(Vendor(status=paths)))
    result = await _connector().collect(ctx)
    assert result.reason == "credential_rejected"
    assert usage.reports == [] and inventory.created == []
    assert result.coverage is not None and result.coverage.answered_sources == 0
    assert "SYNTHETIC-BODY" not in caplog.text + repr(result)


async def test_a_429_stops_the_run_and_keeps_the_old_watermark() -> None:
    vendor = Vendor(status={"/v1/organizations/usage_report/claude_code": 429})
    vendor.headers = {"Retry-After": "30"}
    since = datetime(2026, 12, 12, tzinfo=UTC)
    ctx, usage, _ = context(Recorder(vendor), since=since)
    result = await _connector().collect(ctx)
    assert result.reason == "rate_limited"
    assert result.watermark is None
    assert usage.by_signal("usage")  # what was read completely is kept (stable ids, re-put)


async def test_a_failed_day_signal_holds_the_watermark_at_its_last_good_day() -> None:
    vendor = Vendor()
    vendor.code = {**vendor.code, DAYS[3]: [{"date": "broken"}]}
    ctx, usage, _ = context(Recorder(vendor))
    result = await _connector().collect(ctx)
    assert result.reason == "claude_code_unreadable"
    assert result.watermark == datetime(2026, 12, 15, tzinfo=UTC)
    assert len(usage.by_signal("claude-code")) == 3


async def test_the_watermark_resumes_from_since_and_caps_the_days_per_run() -> None:
    recorder = Recorder(Vendor())
    since = datetime(2026, 12, 1, tzinfo=UTC)
    ctx, _, _ = context(recorder, since=since)
    result = await _connector().collect(ctx)
    analytics = [r for r in recorder.requests if r.url.path.endswith("/analytics/usage")]
    assert analytics[0].url.params["starting_at"] == "2026-12-01T00:00:00Z"
    assert analytics[0].url.params["ending_at"] == "2026-12-08T00:00:00Z"
    assert result.watermark == since + timedelta(days=7)


async def test_government_is_refused_before_any_request() -> None:
    recorder = Recorder(Vendor())
    cfg = config(
        cloud="government",
        credential={
            "kind": "key_vault_secret",
            "secret_uri": "https://ns-test.vault.usgovcloudapi.net/secrets/anthropic-admin",
        },
    )
    ctx, usage, _ = context(recorder, cfg=cfg)
    result = await _connector().collect(ctx)
    assert result.reason == "connector_cloud_unsupported"
    assert recorder.requests == [] and usage.reports == []


async def test_a_missing_credential_makes_no_request() -> None:
    recorder = Recorder(Vendor())
    ctx, _, _ = context(recorder, credentials=broker(present=False))
    result = await _connector().collect(ctx)
    assert result.reason == "connector_credential_unavailable"
    assert recorder.requests == []

    ctx, _, _ = context(recorder, cfg=config(credential={}))
    assert (await _connector().collect(ctx)).reason == "connector_credential_unavailable"


async def test_settings_switch_signals_off() -> None:
    cfg = config(
        settings={
            "usage_enabled": False,
            "cost_enabled": False,
            "inventory_enabled": False,
            "claude_code_enabled": False,
        }
    )
    recorder = Recorder(Vendor())
    ctx, _, _ = context(recorder, cfg=cfg)
    result = await _connector().collect(ctx)
    assert recorder.requests == []
    assert result.watermark is None


async def test_no_marker_reaches_reports_inventory_logs_or_the_result(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    cfg = config(settings={"compliance_enabled": True})
    ctx, usage, inventory = context(Recorder(Vendor()), cfg=cfg)
    result = await _connector().collect(ctx)
    text = usage.dump() + inventory.dump() + caplog.text + repr(result)
    for marker in MARKERS:
        assert marker not in text, marker


async def test_an_http_error_from_the_transport_is_not_swallowed_into_a_zero() -> None:
    def broken(_: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("SYNTHETIC-CONNECT")

    ctx, usage, _ = context(Recorder(broken))
    with pytest.raises(httpx.ConnectError):
        await _connector().collect(ctx)
    assert usage.reports == []


def test_now_is_the_synthetic_clock() -> None:
    assert NOW.tzinfo is UTC
