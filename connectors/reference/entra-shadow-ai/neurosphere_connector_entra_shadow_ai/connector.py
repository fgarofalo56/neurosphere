"""The Entra shadow-AI estate connector (PRP-126 items 4 and 5). Read-only.

Per run, on the deployment's own cloud only:

* consent grants: for each known application, its service principal in the tenant and that
  principal's delegated permission grants, reduced to admin and user grant counts (one snapshot
  per run);
* sign-ins: whole UTC days from the watermark (at most ``MAX_DAYS_PER_RUN``, never further back
  than ``MAX_LOOKBACK_DAYS``, a day inside the 7-day Entra ID Free retention), each read with the
  documented ``createdDateTime`` range filter and reduced in memory to per-application counts.

One ``UsageReport`` per known application and day with sign-ins or grants. A day is emitted
whole or not at all: a failed day stops the run without moving the watermark (so nothing stored
is overwritten with nulls), and a day over the page cap is a recorded gap
(``sign_ins_day_truncated``), never a partial count. Cloud-app discovery is not built.

Credentials: a managed identity only (``ctx.tokens``). Nothing here holds a store client, logs a
body or a token, or calls anything but GET.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from typing import Any, Final

from neurosphere_connector import EstateConnector, RunContext, RunResult, TokenRefusedError
from neurosphere_connector.health import CoverageReport, FreshnessReport
from neurosphere_connector.vault import SecretValue
from neurosphere_contracts.connectors.v1.connector_manifest import ConnectorManifest
from neurosphere_contracts.estate.v1.usage_report import UsageReport
from neurosphere_core.detections.shadow_ai.codec import normalise_app_id
from neurosphere_core.detections.shadow_ai.known_apps import KnownAiApp, KnownAppsError
from neurosphere_core.errors import RateLimitedError

from neurosphere_connector_entra_shadow_ai.aggregate import (
    DEFAULT_MIN_USERS,
    MIN_USERS_FLOOR,
    AppConsent,
    AppDay,
    consent_by_app,
    metrics_for,
    sign_ins_by_app,
)
from neurosphere_connector_entra_shadow_ai.client import (
    NOT_FOUND,
    Budget,
    BudgetExhaustedError,
    get_list,
    get_object,
)
from neurosphere_connector_entra_shadow_ai.hosts import (
    CLOUD_HOSTS,
    cloud_of,
    grants_url,
    graph_scope,
    service_principal_url,
    sign_ins_params,
    sign_ins_url,
)
from neurosphere_connector_entra_shadow_ai.models import (
    RunKey,
    parse_grant,
    parse_sign_in,
)
from neurosphere_connector_entra_shadow_ai.reports import OutputGuardError, day_report
from neurosphere_connector_entra_shadow_ai.signals import SIGNALS, shipped_known_apps

__all__ = [
    "MAX_DAYS_PER_RUN",
    "MAX_LOOKBACK_DAYS",
    "MAX_PAGES_PER_DAY",
    "MAX_REQUESTS_PER_RUN",
    "EntraShadowAiConnector",
]

CREDENTIAL_UNAVAILABLE: Final = "connector_credential_unavailable"
SETTINGS_INVALID: Final = "connector_settings_invalid"
CLOUD_UNSUPPORTED: Final = "connector_cloud_unsupported"
RATE_LIMITED: Final = "rate_limited"
BUDGET_EXHAUSTED: Final = "run_budget_exhausted"
OUTPUT_REJECTED: Final = "shadow_ai_output_rejected"
DAY_TRUNCATED: Final = "sign_ins_day_truncated"
CONSENT_UNREADABLE: Final = "consent_grants_unreadable"
NOTHING_ENABLED: Final = "no_source_enabled"
RETENTION_GAP: Final = "retention_gap"
MAX_REQUESTS_PER_RUN: Final = 400
MAX_DAYS_PER_RUN: Final = 6
MAX_PAGES_PER_DAY: Final = 50
MAX_GRANT_PAGES: Final = 5
#: Entra ID Free keeps sign-ins 7 days; stay a day inside it whatever the licence.
MAX_LOOKBACK_DAYS: Final = 6
#: A day is read only this long after it ended (sign-in latency is not documented: a choice).
SETTLE: Final = timedelta(hours=6)


def _setting(ctx: RunContext, key: str) -> Any:
    raw: Any = ctx.config.settings.get(key)
    return getattr(raw, "root", raw)


def _min_users(ctx: RunContext) -> int:
    raw = _setting(ctx, "min_users_reported")
    if raw is None:
        return DEFAULT_MIN_USERS
    if not isinstance(raw, int) or isinstance(raw, bool) or not MIN_USERS_FLOOR <= raw <= 1000:
        raise ValueError("min_users_reported out of range")
    return raw


def _days(ctx: RunContext, now: datetime) -> list[date]:
    """Whole UTC days to read this run, oldest first."""
    last = (now - SETTLE).astimezone(UTC).date() - timedelta(days=1)
    oldest = now.astimezone(UTC).date() - timedelta(days=MAX_LOOKBACK_DAYS)
    start = ctx.since.astimezone(UTC).date() if ctx.since else oldest
    start = max(start, oldest)
    out: list[date] = []
    day = start
    while day <= last and len(out) < MAX_DAYS_PER_RUN:
        out.append(day)
        day += timedelta(days=1)
    return out


def _older_than_lookback(since: datetime, now: datetime) -> bool:
    oldest = now.astimezone(UTC).date() - timedelta(days=MAX_LOOKBACK_DAYS)
    return since.astimezone(UTC).date() < oldest


def _day_end(day: date) -> datetime:
    return datetime.combine(day + timedelta(days=1), time.min, tzinfo=UTC)


class EntraShadowAiConnector(EstateConnector):
    def __init__(self, manifest: ConnectorManifest) -> None:
        super().__init__()
        self._manifest = manifest

    @property
    def manifest(self) -> ConnectorManifest:
        return self._manifest

    async def collect(self, ctx: RunContext) -> RunResult:
        domain_id = ctx.config.domain_ids[0].root
        cloud = cloud_of(domain_id)
        if cloud is None:
            return RunResult(reason=CLOUD_UNSUPPORTED)
        host = CLOUD_HOSTS[cloud]
        try:
            known = shipped_known_apps().merged(
                _setting(ctx, "known_apps_add"), _setting(ctx, "known_apps_exclude")
            )
            min_users = _min_users(ctx)
        except (KnownAppsError, ValueError):
            return RunResult(reason=SETTINGS_INVALID)
        do_sign_ins = _setting(ctx, "sign_ins_enabled") is not False
        do_consent = _setting(ctx, "consent_enabled") is not False
        if not do_sign_ins and not do_consent:
            return RunResult(reason=NOTHING_ENABLED)
        credential = ctx.config.credential
        if credential is None or credential.kind != "managed_identity":
            return RunResult(reason=CREDENTIAL_UNAVAILABLE)
        try:
            token = await ctx.tokens.get(graph_scope(host))
        except TokenRefusedError:
            return RunResult(reason=CREDENTIAL_UNAVAILABLE)

        now = ctx.clock()
        days = _days(ctx, now)
        # Days between the resume point and the lookback can no longer be read.
        gap = do_sign_ins and ctx.since is not None and _older_than_lookback(ctx.since, now)
        if not do_sign_ins:
            # Consent is a snapshot of now: one day holds it, and the sign-in resume point stays.
            days = days[-1:]
        expected = len(SIGNALS)
        if not days:
            return RunResult(
                coverage=CoverageReport(
                    expected_sources=expected, answered_sources=0, partial=True
                ),
                freshness=FreshnessReport(lag_ms=None, watermark=ctx.since, observed_at=now),
                watermark=ctx.since,
            )
        budget = Budget(MAX_REQUESTS_PER_RUN)
        key = RunKey()
        reason: str | None = None
        consent: dict[str, AppConsent] | None = None
        watermark: datetime | None = None
        answered: set[str] = set()
        try:
            if do_consent:
                consent = await _read_consent(ctx, host, token, budget, known.apps, key)
                if consent is None:
                    reason = CONSENT_UNREADABLE
                else:
                    answered.add("consent")
            ids = {a.app_id for a in known.apps}
            for day in days:
                per_app: dict[str, AppDay] = {}
                truncated = False
                if do_sign_ins:
                    start = datetime.combine(day, time.min, tzinfo=UTC)
                    listed = await get_list(
                        ctx.http,
                        sign_ins_url(host),
                        token,
                        budget,
                        params=sign_ins_params(start, _day_end(day) - timedelta(seconds=1)),
                        max_pages=MAX_PAGES_PER_DAY,
                    )
                    if listed.reason is not None:
                        reason = reason or listed.reason
                        break  # watermark stays before this day: it is re-read next run
                    if listed.truncated:
                        # A recorded gap: never a partial count. Each application gets a report
                        # with null sign-ins, so the day reads as unknown and not as absent.
                        reason = reason or DAY_TRUNCATED
                        truncated = True
                    else:
                        rows = (parse_sign_in(item, key) for item in listed.items)
                        per_app = sign_ins_by_app((r for r in rows if r is not None), ids, day)
                        answered.add("sign_ins")
                try:
                    for app in known.apps:
                        report = _report(
                            ctx,
                            app,
                            day,
                            per_app,
                            consent,
                            do_sign_ins and not truncated,
                            min_users,
                            now,
                            keep_empty=truncated,
                        )
                        if report is not None:
                            await ctx.usage.emit(report)
                except OutputGuardError:
                    reason = reason or OUTPUT_REJECTED
                    break
                if do_sign_ins:
                    watermark = _day_end(day)
        except RateLimitedError:
            reason = RATE_LIMITED
        except BudgetExhaustedError:
            reason = reason or BUDGET_EXHAUSTED
        return RunResult(
            # Three sources are expected; cloud-app discovery is not built, so coverage is always
            # partial and that source never counts as answered.
            coverage=CoverageReport(
                expected_sources=expected, answered_sources=len(answered), partial=True
            ),
            freshness=FreshnessReport(lag_ms=None, watermark=watermark, observed_at=now),
            watermark=watermark or ctx.since,
            reason=reason or (RETENTION_GAP if gap else None),
        )


def _report(
    ctx: RunContext,
    app: KnownAiApp,
    day: date,
    per_app: dict[str, AppDay],
    consent: dict[str, AppConsent] | None,
    sign_ins_collected: bool,
    min_users: int,
    now: datetime,
    *,
    keep_empty: bool = False,
) -> UsageReport | None:
    seen = per_app.get(app.app_id)
    grants = consent.get(app.app_id) if consent is not None else None
    if (
        not keep_empty
        and seen is None
        and (grants is None or (grants.admin == 0 and grants.user == 0))
    ):
        return None  # nothing to say about this application on this day
    return day_report(
        app_key=app.key,
        day=day,
        metrics=metrics_for(
            app.app_id,
            seen,
            grants if consent is not None else None,
            sign_ins_collected=sign_ins_collected,
            min_users=min_users,
        ),
        connector_id=ctx.config.connector_id.root,
        domain_id=ctx.config.domain_ids[0].root,
        now=now,
    )


async def _read_consent(
    ctx: RunContext,
    host: str,
    token: SecretValue,
    budget: Budget,
    apps: tuple[KnownAiApp, ...],
    key: RunKey,
) -> dict[str, AppConsent] | None:
    """Grant counts per known application; None when any read failed (unknown, never 0)."""
    out: dict[str, AppConsent] = {}
    for app in apps:
        body, reason = await get_object(
            ctx.http, service_principal_url(host, app.app_id), token, budget
        )
        if reason == NOT_FOUND:
            out[app.app_id] = AppConsent()  # no service principal in the tenant: no grant exists
            continue
        object_id = normalise_app_id(body.get("id")) if body is not None else None
        if reason is not None or object_id is None:
            return None  # the id becomes a path segment: only a GUID is used
        listed = await get_list(
            ctx.http, grants_url(host, object_id), token, budget, max_pages=MAX_GRANT_PAGES
        )
        if not listed.complete:
            return None
        rows = (parse_grant(item, key) for item in listed.items)
        out[app.app_id] = consent_by_app(r for r in rows if r is not None)
    return out
