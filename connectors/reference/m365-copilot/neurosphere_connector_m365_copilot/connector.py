"""The Microsoft 365 Copilot estate connector (PRP-122). Read-only, Commercial only.

Per run, each behind its own flag:

* usage: one Graph v1.0 Copilot usage report, reduced to aggregate counts (``usage.py``);
* audit: whole one-hour availability windows of ``Audit.General`` since the last watermark,
  reduced to interaction counts (``audit.py``).

Copilot Studio agent inventory is not built (the documented API is delegated-user only), so the
connector creates no catalog entity and the inventory signal never counts as answered. Nothing
here holds a store client, starts an audit subscription or writes to Microsoft 365. Credentials:
a managed identity only (``ctx.tokens``); a token is a ``SecretValue`` that is never logged,
stored or raised.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any, Final

from neurosphere_connector import EstateConnector, RunContext, RunResult, TokenRefusedError
from neurosphere_connector.health import CoverageReport, FreshnessReport
from neurosphere_contracts.connectors.v1.connector_manifest import ConnectorManifest
from neurosphere_core.errors import RateLimitedError

from neurosphere_connector_m365_copilot.audit import WindowResult, read_split_window, read_window
from neurosphere_connector_m365_copilot.client import Budget, BudgetExhaustedError, get
from neurosphere_connector_m365_copilot.guard import ContentGuardError
from neurosphere_connector_m365_copilot.hosts import (
    GRAPH_SCOPE,
    MANAGE_SCOPE,
    USAGE_PERIODS,
    cloud_of,
    tenant_id_of,
    usage_url,
)
from neurosphere_connector_m365_copilot.reports import audit_report, usage_report
from neurosphere_connector_m365_copilot.signals import SIGNALS
from neurosphere_connector_m365_copilot.usage import parse_usage_csv

__all__ = [
    "MAX_REQUESTS_PER_RUN",
    "MAX_SPLIT_REQUESTS_PER_RUN",
    "MAX_WINDOWS_PER_RUN",
    "M365CopilotConnector",
]

_log = logging.getLogger("neurosphere_connector_m365_copilot")

CREDENTIAL_UNAVAILABLE: Final = "connector_credential_unavailable"
SETTINGS_INVALID: Final = "connector_settings_invalid"
CLOUD_UNSUPPORTED: Final = "connector_cloud_unsupported"
RATE_LIMITED: Final = "rate_limited"
BUDGET_EXHAUSTED: Final = "run_budget_exhausted"
OUTPUT_REJECTED: Final = "m365_output_rejected"
USAGE_UNREADABLE: Final = "usage_report_unreadable"
WINDOW_TRUNCATED: Final = "audit_window_truncated"
RETENTION_GAP: Final = "retention_gap"
MAX_REQUESTS_PER_RUN: Final = 120
#: What reading over-cap windows again in slices may cost, out of what the run has left.
MAX_SPLIT_REQUESTS_PER_RUN: Final = 80
MAX_WINDOWS_PER_RUN: Final = 24
#: The API serves content whose start is at most 7 days back; stay a day inside it.
MAX_LOOKBACK: Final = timedelta(days=6)
WINDOW: Final = timedelta(hours=1)
DEFAULT_PERIOD: Final = "D28"


def _setting(ctx: RunContext, key: str) -> Any:
    raw: Any = ctx.config.settings.get(key)
    return getattr(raw, "root", raw)


def _floor_hour(moment: datetime) -> datetime:
    return moment.astimezone(UTC).replace(minute=0, second=0, microsecond=0)


class M365CopilotConnector(EstateConnector):
    def __init__(self, manifest: ConnectorManifest) -> None:
        super().__init__()
        self._manifest = manifest

    @property
    def manifest(self) -> ConnectorManifest:
        return self._manifest

    async def collect(self, ctx: RunContext) -> RunResult:
        domain_id = ctx.config.domain_ids[0].root
        if cloud_of(domain_id) != "commercial":
            return RunResult(reason=CLOUD_UNSUPPORTED)
        tenant = tenant_id_of(_setting(ctx, "tenant_id"))
        period = _setting(ctx, "usage_period") or DEFAULT_PERIOD
        if tenant is None or period not in USAGE_PERIODS:
            return RunResult(reason=SETTINGS_INVALID)
        do_usage = _setting(ctx, "usage_enabled") is not False
        do_audit = _setting(ctx, "audit_enabled") is not False
        credential = ctx.config.credential
        if credential is None or credential.kind != "managed_identity":
            return RunResult(reason=CREDENTIAL_UNAVAILABLE)
        try:
            graph_token = await ctx.tokens.get(GRAPH_SCOPE) if do_usage else None
            manage_token = await ctx.tokens.get(MANAGE_SCOPE) if do_audit else None
        except TokenRefusedError:
            return RunResult(reason=CREDENTIAL_UNAVAILABLE)

        budget = Budget(MAX_REQUESTS_PER_RUN)
        now = ctx.clock()
        connector_id = ctx.config.connector_id.root
        answered = 0
        reason: str | None = None
        watermark: datetime | None = None
        try:
            if graph_token is not None:
                reply = await get(ctx.http, usage_url(period), graph_token, budget)
                snapshot = (
                    parse_usage_csv(reply.content, USAGE_PERIODS[period]) if reply.ok else None
                )
                if snapshot is None:
                    reason = reply.reason or USAGE_UNREADABLE
                else:
                    try:
                        report = usage_report(
                            snapshot, connector_id=connector_id, domain_id=domain_id, now=now
                        )
                    except ContentGuardError:
                        reason = OUTPUT_REJECTED
                    else:
                        await ctx.usage.emit(report)
                        answered += 1
            if manage_token is not None:
                audit_reasons, watermark, ok = await self._audit(
                    ctx, manage_token, budget, tenant, domain_id, connector_id, now
                )
                answered += ok
                found = list(dict.fromkeys(filter(None, [reason, *audit_reasons])))
                if len(found) > 1:
                    # The run result holds one code; the others are reported here.
                    _log.warning(
                        "m365 copilot run degraded for more than one reason",
                        extra={
                            "event": "connector.m365_degraded",
                            "reasons": found,
                        },
                    )
                reason = found[0] if found else None
        except RateLimitedError:
            reason = RATE_LIMITED
        except BudgetExhaustedError:
            reason = reason or BUDGET_EXHAUSTED
        return RunResult(
            # Three signals are expected; the agent inventory is not built, so it is never
            # answered and coverage is always partial.
            coverage=CoverageReport(
                expected_sources=len(SIGNALS), answered_sources=answered, partial=True
            ),
            freshness=FreshnessReport(lag_ms=None, watermark=watermark, observed_at=now),
            watermark=watermark,
            reason=reason,
        )

    async def _audit(
        self,
        ctx: RunContext,
        token: Any,
        budget: Budget,
        tenant: str,
        domain_id: str,
        connector_id: str,
        now: datetime,
    ) -> tuple[list[str], datetime | None, bool]:
        """Read whole windows from the watermark; return (reasons, new watermark, answered).

        Every window is read once, up to the present, before any over-cap window is split, so a
        busy hour never takes the requests a later window needs. The watermark only passes windows
        that were read, or whose gap is in the reasons.
        """
        end_limit = _floor_hour(now)
        start = _floor_hour(ctx.since) if ctx.since else end_limit - timedelta(hours=24)
        oldest = _floor_hour(now - MAX_LOOKBACK)
        reasons: list[str] = []
        if start < oldest:
            reasons.append(RETENTION_GAP)
            start = oldest
        stopped: str | None = None
        watermark: datetime | None = None
        over_cap: list[tuple[datetime, int]] = []
        window_start = start
        windows = 0

        async def emit(begin: datetime, found: WindowResult) -> None:
            try:
                report = audit_report(
                    start=begin,
                    end=begin + WINDOW,
                    interactions=found.interactions,
                    agent_interactions=found.agent_interactions,
                    distinct_users=len(found.users),
                    connector_id=connector_id,
                    domain_id=domain_id,
                    now=now,
                )
            except ContentGuardError:
                reasons.append(OUTPUT_REJECTED)
            else:
                await ctx.usage.emit(report)

        while window_start + WINDOW <= end_limit and windows < MAX_WINDOWS_PER_RUN:
            window_end = window_start + WINDOW
            try:
                found = await read_window(
                    ctx.http, token, budget, tenant, window_start, window_end, ctx.pseudonymize
                )
            except BudgetExhaustedError:
                stopped = BUDGET_EXHAUSTED
                break
            windows += 1
            if found.reason is not None:
                if watermark is None:
                    # Nothing was passed: the next run repeats this one, so the error comes first.
                    return [found.reason, *reasons], None, False
                stopped = found.reason
                break
            if found.over_cap:
                over_cap.append((window_start, found.listed))
            elif found.truncated:
                # A recorded gap: the same window would end the same way, so move past it.
                reasons.append(WINDOW_TRUNCATED)
            elif found.blobs:
                await emit(window_start, found)
            watermark = window_end
            window_start = window_end

        split_budget = Budget(min(MAX_SPLIT_REQUESTS_PER_RUN, budget.remaining))
        for begin, listed in over_cap:
            try:
                found = await read_split_window(
                    ctx.http,
                    token,
                    split_budget,
                    tenant,
                    begin,
                    begin + WINDOW,
                    ctx.pseudonymize,
                    listed=listed,
                )
            except BudgetExhaustedError:
                found = WindowResult(truncated=True)
            except RateLimitedError:
                # The hours already read are kept; ask for nothing more in this run.
                split_budget.remaining = 0
                found = WindowResult(reason=RATE_LIMITED)
            if found.truncated or found.reason is not None:
                # A recorded gap. A failed slice does not hold the watermark back.
                gaps = [WINDOW_TRUNCATED, *([found.reason] if found.reason else [])]
                reasons.extend(gaps)
            elif found.blobs:
                await emit(begin, found)
        if stopped is not None:
            # After the gaps: those hours are passed for good, a stopped read is repeated.
            reasons.append(stopped)
        return reasons, watermark, watermark is not None
