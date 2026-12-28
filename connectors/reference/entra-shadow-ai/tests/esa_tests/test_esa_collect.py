"""Identity aggregation, small-cell rule, coverage honesty and failures (PRP-126 items 4, 5)."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from neurosphere_connector_entra_shadow_ai import DESCRIPTOR, EntraShadowAiConnector
from neurosphere_connector_entra_shadow_ai.connector import MAX_DAYS_PER_RUN, MAX_LOOKBACK_DAYS
from neurosphere_contracts.estate.v1.usage_report import UsageReport

from .esa_fakes import (
    ADDED_APP,
    APP,
    MARKERS,
    NOW,
    OTHER_APP,
    SINCE,
    UNKNOWN_APP,
    Recorder,
    Tokens,
    config,
    context,
    day_sign_ins,
    grant,
    graph,
    person,
    sign_in,
)

DAY = "20261218"


def connector() -> EntraShadowAiConnector:
    return EntraShadowAiConnector(DESCRIPTOR.conformance_factory().manifest)


def metric(report: UsageReport, name: str) -> tuple[float | None, int | None]:
    found = [m for m in report.metrics if m.metric == name]
    assert len(found) == 1
    return found[0].value, found[0].suppressed_below


def _grants() -> dict[str, list[dict[str, Any]]]:
    return {
        APP.app_id: [grant("AllPrincipals"), *(grant("Principal", n) for n in range(6))],
    }


async def test_one_aggregate_per_known_application_and_day() -> None:
    signs = [
        *day_sign_ins(APP.app_id, users=6),
        *day_sign_ins(UNKNOWN_APP, users=9),
        sign_in(APP.app_id, 0, SINCE + timedelta(hours=1), error=50126),  # failed: not counted
    ]
    rec = Recorder(graph(sign_ins=signs, grants=_grants()))
    ctx, sink = context(rec)
    result = await connector().collect(ctx)
    assert result.reason is None
    reports = sink.by_key()
    assert set(reports) == {f"esa-{APP.key}-{DAY}"}
    report = reports[f"esa-{APP.key}-{DAY}"]
    assert report.source_system == "other"
    assert report.granularity == "day"
    assert report.per_user_available is False
    assert report.period_start.root == "2026-12-18T00:00:00Z"
    assert report.period_end.root == "2026-12-18T23:59:59Z"
    assert metric(report, "active_users") == (6.0, None)
    assert metric(report, "sign_ins") == (12.0, None)
    assert metric(report, "consent_grants_admin") == (1.0, None)
    assert metric(report, "consent_grants_user") == (6.0, None)
    assert {m.feature for m in report.metrics} == {f"app-{APP.app_id}"}
    assert result.watermark == datetime(2026, 12, 19, tzinfo=UTC)
    assert result.coverage.expected_sources == 3
    assert result.coverage.answered_sources == 2
    assert result.coverage.partial is True  # cloud-app discovery is never collected


@pytest.mark.parametrize(("users", "suppressed"), [(1, True), (4, True), (5, False), (6, False)])
async def test_small_cell_boundary(users: int, suppressed: bool) -> None:
    rec = Recorder(graph(sign_ins=day_sign_ins(APP.app_id, users=users)))
    ctx, sink = context(rec, cfg=config(settings={"consent_enabled": False}))
    await connector().collect(ctx)
    report = sink.reports[0]
    if suppressed:
        assert metric(report, "active_users") == (None, 5)
        assert metric(report, "sign_ins") == (None, None)  # withheld: no finer than the bucket
    else:
        assert metric(report, "active_users") == (float(users), None)
        assert metric(report, "sign_ins") == (float(users * 2), None)


async def test_the_threshold_is_a_setting_with_a_floor() -> None:
    rec = Recorder(graph(sign_ins=day_sign_ins(APP.app_id, users=3)))
    ctx, sink = context(rec, cfg=config(settings={"min_users_reported": 2}))
    await connector().collect(ctx)
    assert metric(sink.reports[0], "active_users") == (3.0, None)
    ctx, sink = context(rec, cfg=config(settings={"min_users_reported": 1}))
    assert (await connector().collect(ctx)).reason == "connector_settings_invalid"
    assert sink.reports == []


async def test_small_consenting_groups_are_suppressed_too() -> None:
    grants = {APP.app_id: [grant("Principal", 1), grant("Principal", 2)]}
    rec = Recorder(graph(sign_ins=[], grants=grants))
    ctx, sink = context(rec)
    await connector().collect(ctx)
    report = sink.reports[0]
    assert metric(report, "consent_grants_user") == (None, 5)
    assert metric(report, "consent_grants_admin") == (0.0, None)
    assert metric(report, "sign_ins") == (0.0, None)  # collected and none: a known zero


async def test_a_disabled_source_is_null_never_zero() -> None:
    rec = Recorder(graph(sign_ins=day_sign_ins(APP.app_id, users=6), grants=_grants()))
    ctx, sink = context(rec, cfg=config(settings={"consent_enabled": False}))
    result = await connector().collect(ctx)
    assert metric(sink.reports[0], "consent_grants_admin") == (None, None)
    assert metric(sink.reports[0], "consent_grants_user") == (None, None)
    assert rec.count("/oauth2PermissionGrants") == 0
    assert result.coverage.answered_sources == 1

    rec = Recorder(graph(sign_ins=day_sign_ins(APP.app_id, users=6), grants=_grants()))
    ctx, sink = context(rec, cfg=config(settings={"sign_ins_enabled": False}))
    await connector().collect(ctx)
    assert rec.count("/auditLogs/signIns") == 0
    assert metric(sink.reports[0], "sign_ins") == (None, None)
    assert metric(sink.reports[0], "active_users") == (None, None)


async def test_a_failed_consent_read_is_unknown_not_zero() -> None:
    rec = Recorder(graph(sign_ins=day_sign_ins(APP.app_id, users=6), sp_status=403))
    ctx, sink = context(rec)
    result = await connector().collect(ctx)
    assert result.reason == "consent_grants_unreadable"
    assert metric(sink.reports[0], "consent_grants_admin") == (None, None)
    assert metric(sink.reports[0], "sign_ins") == (12.0, None)


@pytest.mark.parametrize(("status", "reason"), [(403, "identity_consent_missing"), (500, None)])
async def test_a_failed_sign_in_read_stores_nothing_and_keeps_the_watermark(
    status: int, reason: str | None
) -> None:
    rec = Recorder(graph(sign_in_status=status, grants=_grants()))
    ctx, sink = context(rec)
    result = await connector().collect(ctx)
    assert result.reason == (reason or "identity_vendor_error")
    assert sink.reports == []  # nothing stored, so nothing earlier is overwritten
    assert result.watermark == SINCE


async def test_rate_limit_stops_the_run_with_a_code() -> None:
    rec = Recorder(graph(sign_in_status=429))
    ctx, sink = context(rec)
    result = await connector().collect(ctx)
    assert result.reason == "rate_limited"
    assert sink.reports == []
    assert result.watermark == SINCE


async def test_a_day_over_the_page_cap_is_a_gap_not_a_partial_count() -> None:
    rec = Recorder(graph(sign_ins=day_sign_ins(APP.app_id, users=6), endless=True))
    ctx, sink = context(rec, cfg=config(settings={"consent_enabled": False}))
    result = await connector().collect(ctx)
    assert result.reason == "sign_ins_day_truncated"
    # The day is stored as unknown (null), never as a partial count and never as 0.
    assert sink.reports
    assert all(metric(r, "sign_ins") == (None, None) for r in sink.reports)
    assert all(metric(r, "active_users") == (None, None) for r in sink.reports)
    assert result.watermark == datetime(2026, 12, 19, tzinfo=UTC)


async def test_a_paging_link_to_another_host_is_not_followed() -> None:
    rec = Recorder(
        graph(sign_ins=day_sign_ins(APP.app_id, users=6), pages=2, next_host="evil.example.test")
    )
    ctx, sink = context(rec, cfg=config(settings={"consent_enabled": False}))
    result = await connector().collect(ctx)
    assert rec.hosts == {"graph.microsoft.com"}
    assert result.reason == "sign_ins_day_truncated"
    assert all(metric(r, "sign_ins") == (None, None) for r in sink.reports)


async def test_paging_follows_next_links_on_the_same_host() -> None:
    rec = Recorder(graph(sign_ins=day_sign_ins(APP.app_id, users=6), pages=3))
    ctx, sink = context(rec, cfg=config(settings={"consent_enabled": False}))
    await connector().collect(ctx)
    assert rec.count("/auditLogs/signIns") == 3
    assert metric(sink.reports[0], "sign_ins") == (12.0, None)


async def test_every_sign_in_request_carries_the_day_range_filter() -> None:
    rec = Recorder(graph(sign_ins=[]))
    ctx, _ = context(rec, cfg=config(settings={"consent_enabled": False}))
    await connector().collect(ctx)
    first = rec.requests[0]
    assert first.url.params["$filter"] == (
        "createdDateTime ge 2026-12-18T00:00:00Z and createdDateTime le 2026-12-18T23:59:59Z"
    )


async def test_a_first_run_stays_inside_the_free_retention_window() -> None:
    rec = Recorder(graph(sign_ins=[]))
    ctx, _ = context(rec, cfg=config(settings={"consent_enabled": False}), since=None)
    result = await connector().collect(ctx)
    filters = [r.url.params["$filter"] for r in rec.requests]
    assert len(filters) == MAX_DAYS_PER_RUN
    oldest = (NOW - timedelta(days=MAX_LOOKBACK_DAYS)).strftime("%Y-%m-%d")
    assert filters[0].startswith(f"createdDateTime ge {oldest}T00:00:00Z")
    assert result.watermark == datetime(2026, 12, 19, tzinfo=UTC)


async def test_a_caught_up_run_makes_no_request() -> None:
    rec = Recorder(graph(sign_ins=[]))
    ctx, sink = context(rec, since=datetime(2026, 12, 19, tzinfo=UTC))
    result = await connector().collect(ctx)
    assert rec.requests == []
    assert sink.reports == []
    assert result.watermark == datetime(2026, 12, 19, tzinfo=UTC)


async def test_customer_additions_and_exclusions() -> None:
    signs = [*day_sign_ins(ADDED_APP, users=6), *day_sign_ins(APP.app_id, users=6)]
    settings = {"known_apps_add": f"my-ai={ADDED_APP}", "known_apps_exclude": APP.key}
    rec = Recorder(graph(sign_ins=signs))
    ctx, sink = context(rec, cfg=config(settings={**settings, "consent_enabled": False}))
    await connector().collect(ctx)
    assert set(sink.by_key()) == {f"esa-my-ai-{DAY}"}


@pytest.mark.parametrize(
    "settings",
    [
        {"known_apps_add": "not a pair"},
        {"known_apps_add": "UPPER=x"},
        {"known_apps_exclude": "bad key!"},
        {"sign_ins_enabled": False, "consent_enabled": False},
    ],
)
async def test_bad_settings_make_no_request(settings: dict[str, Any]) -> None:
    rec = Recorder(graph())
    ctx, sink = context(rec, cfg=config(settings=settings))
    result = await connector().collect(ctx)
    assert result.reason in ("connector_settings_invalid", "no_source_enabled")
    assert rec.requests == []
    assert sink.reports == []


async def test_a_missing_credential_makes_no_request() -> None:
    rec = Recorder(graph())
    ctx, _ = context(rec, cfg=config(credential={}))
    assert (await connector().collect(ctx)).reason == "connector_credential_unavailable"
    assert rec.requests == []


async def test_a_refused_token_makes_no_request() -> None:
    rec = Recorder(graph())
    ctx, _ = context(rec, tokens=Tokens(refuse=True))
    assert (await connector().collect(ctx)).reason == "connector_credential_unavailable"
    assert rec.requests == []


async def test_government_uses_only_the_government_graph_host() -> None:
    tokens = Tokens()
    rec = Recorder(graph(sign_ins=day_sign_ins(APP.app_id, users=6), grants=_grants()))
    ctx, sink = context(rec, cfg=config(cloud="government"), tokens=tokens)
    await connector().collect(ctx)
    assert rec.hosts == {"graph.microsoft.us"}
    assert tokens.asked == ["https://graph.microsoft.us/.default"]
    assert all(r.cloud.root == "government" for r in sink.reports)


async def test_commercial_uses_only_the_commercial_graph_host() -> None:
    tokens = Tokens()
    rec = Recorder(graph(sign_ins=[], grants=_grants()))
    ctx, _ = context(rec, tokens=tokens)
    await connector().collect(ctx)
    assert rec.hosts == {"graph.microsoft.com"}
    assert tokens.asked == ["https://graph.microsoft.com/.default"]


async def test_only_get_is_ever_sent() -> None:
    rec = Recorder(graph(sign_ins=day_sign_ins(APP.app_id, users=6), grants=_grants()))
    ctx, _ = context(rec)
    await connector().collect(ctx)
    assert rec.requests
    assert {r.method for r in rec.requests} == {"GET"}


async def test_no_person_data_reaches_a_sink_the_result_or_a_log(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    signs = [*day_sign_ins(APP.app_id, users=7), *day_sign_ins(OTHER_APP.app_id, users=2)]
    rec = Recorder(graph(sign_ins=signs, grants=_grants()))
    ctx, sink = context(rec)
    result = await connector().collect(ctx)
    outputs = sink.dump() + result.model_dump_json() + caplog.text
    for marker in (*MARKERS, *(person(n) for n in range(7))):
        assert marker not in outputs
    assert len(sink.reports) == 2


@pytest.mark.parametrize("status", [401, 403, 404, 500, 429])
async def test_error_paths_carry_no_person_data_or_token(
    status: int, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    rec = Recorder(graph(sign_in_status=status, sp_status=status))
    ctx, sink = context(rec)
    try:
        result = await connector().collect(ctx)
    except Exception as exc:  # pragma: no cover - collect reports reasons, it does not raise
        text = repr(exc)
    else:
        text = result.model_dump_json()
    for marker in MARKERS:
        assert marker not in text + caplog.text + sink.dump()


async def test_a_resume_point_past_the_lookback_reports_a_retention_gap() -> None:
    rec = Recorder(graph(sign_ins=day_sign_ins(APP.app_id, users=6)))
    ctx, _ = context(rec, since=SINCE - timedelta(days=30))
    result = await connector().collect(ctx)
    assert result.reason == "retention_gap"


async def test_with_sign_ins_off_the_sign_in_resume_point_does_not_move() -> None:
    rec = Recorder(graph(grants=[]))
    ctx, sink = context(rec, cfg=config(settings={"sign_ins_enabled": False}))
    result = await connector().collect(ctx)
    assert result.watermark == SINCE
    assert len({r.period_start.root for r in sink.reports}) <= 1
