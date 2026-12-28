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

from neurosphere_connector_m365_copilot.audit import read_complete_window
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
MAX_REQUESTS_PER_RUN: Final = 120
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
                audit_reason, watermark, ok = await self._audit(
                    ctx, manage_token, budget, tenant, domain_id, connector_id, now
                )
                answered += ok
                if reason and audit_reason and reason != audit_reason:
                    # The run result holds one code; the others are reported here.
                    _log.warning(
                        "m365 copilot run degraded for more than one reason",
                        extra={
                            "event": "connector.m365_degraded",
                            "reasons": [reason, audit_reason],
                        },
                    )
                reason = reason or audit_reason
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
    ) -> tuple[str | None, datetime | None, bool]:
        """Read whole windows from the watermark; return (reason, new watermark, answered)."""
        end_limit = _floor_hour(now)
        start = _floor_hour(ctx.since) if ctx.since else end_limit - timedelta(hours=24)
        start = max(start, _floor_hour(now - MAX_LOOKBACK))
        watermark: datetime | None = None
        reason: str | None = None
        read_any = False
        window_start = start
        windows = 0
        while window_start + WINDOW <= end_limit and windows < MAX_WINDOWS_PER_RUN:
            window_end = window_start + WINDOW
            try:
                found = await read_complete_window(
                    ctx.http, token, budget, tenant, window_start, window_end, ctx.pseudonymize
                )
            except BudgetExhaustedError:
                if windows == 0:
                    # Only a window split many times can spend a whole run: no later run would
                    # finish it either, so it is a recorded gap.
                    return reason or WINDOW_TRUNCATED, window_end, read_any
                return reason or BUDGET_EXHAUSTED, watermark, read_any
            windows += 1
            if found.reason is not None:
                return reason or found.reason, watermark, read_any
            if found.truncated:
                # A recorded gap: even its shortest slices are over the cap, so move past it.
                reason = reason or WINDOW_TRUNCATED
            elif found.blobs:
                try:
                    report = audit_report(
                        start=window_start,
                        end=window_end,
                        interactions=found.interactions,
                        agent_interactions=found.agent_interactions,
                        distinct_users=len(found.users),
                        connector_id=connector_id,
                        domain_id=domain_id,
                        now=now,
                    )
                except ContentGuardError:
                    reason = reason or OUTPUT_REJECTED
                else:
                    await ctx.usage.emit(report)
            read_any = True
            watermark = window_end
            window_start = window_end
        return reason, watermark, read_any
