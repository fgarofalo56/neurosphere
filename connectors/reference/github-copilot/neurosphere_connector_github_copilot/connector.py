"""The GitHub Copilot estate connector (PRP-123). Read-only, github.com, Commercial only.

Per run, each behind its own flag:

* seats: the seat listing reduced to counts (``seats.py``), emitted only when read completely;
* usage: the organization 28-day report reduced to daily aggregates (``metrics.py``).

Audit events are not built (see the verification file), so coverage is always partial and the
audit signal never counts as answered. Nothing here calls a write endpoint, holds a store client
or keeps a token: the credential is resolved per run through the broker and is a ``SecretValue``.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any, Final

from neurosphere_connector import EstateConnector, RunContext, RunResult
from neurosphere_connector.health import CoverageReport, FreshnessReport
from neurosphere_contracts.connectors.v1.connector_manifest import ConnectorManifest
from neurosphere_core.errors import (
    CapabilityUnavailableError,
    DependencyTransientError,
    RateLimitedError,
)

from neurosphere_connector_github_copilot.client import Budget, BudgetExhaustedError
from neurosphere_connector_github_copilot.guard import ContentGuardError
from neurosphere_connector_github_copilot.hosts import cloud_of, org_of
from neurosphere_connector_github_copilot.metrics import read_metrics
from neurosphere_connector_github_copilot.reports import day_report, seats_report
from neurosphere_connector_github_copilot.seats import read_seats
from neurosphere_connector_github_copilot.signals import SIGNALS

__all__ = ["MAX_REQUESTS_PER_RUN", "GitHubCopilotConnector"]

CREDENTIAL_UNAVAILABLE: Final = "connector_credential_unavailable"
SETTINGS_INVALID: Final = "connector_settings_invalid"
CLOUD_UNSUPPORTED: Final = "connector_cloud_unsupported"
RATE_LIMITED: Final = "rate_limited"
BUDGET_EXHAUSTED: Final = "run_budget_exhausted"
OUTPUT_REJECTED: Final = "github_output_rejected"
CREDENTIAL_NAME: Final = "primary"
MAX_REQUESTS_PER_RUN: Final = 100


def _setting(ctx: RunContext, key: str) -> Any:
    raw: Any = ctx.config.settings.get(key)
    return getattr(raw, "root", raw)


class GitHubCopilotConnector(EstateConnector):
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
        org = org_of(_setting(ctx, "organization"))
        if org is None:
            return RunResult(reason=SETTINGS_INVALID)
        do_seats = _setting(ctx, "seats_enabled") is not False
        do_usage = _setting(ctx, "usage_enabled") is not False
        credential = ctx.config.credential
        if credential is None or credential.kind != "key_vault_secret":
            return RunResult(reason=CREDENTIAL_UNAVAILABLE)
        try:
            token = await ctx.credentials.get(CREDENTIAL_NAME)
        except (CapabilityUnavailableError, DependencyTransientError):
            return RunResult(reason=CREDENTIAL_UNAVAILABLE)

        budget = Budget(MAX_REQUESTS_PER_RUN)
        now = ctx.clock()
        connector_id = ctx.config.connector_id.root
        answered = 0
        reason: str | None = None
        watermark: datetime | None = None
        try:
            if do_seats:
                seats = await read_seats(ctx.http, token, budget, org, ctx.pseudonymize, now)
                if not seats.complete:
                    reason = seats.reason
                else:
                    try:
                        report = seats_report(
                            seats, connector_id=connector_id, domain_id=domain_id, now=now
                        )
                    except ContentGuardError:
                        reason = OUTPUT_REJECTED
                    else:
                        await ctx.usage.emit(report)
                        answered += 1
            if do_usage:
                usage_reason, watermark, ok = await self._usage(
                    ctx, token, budget, org, domain_id, connector_id, now
                )
                answered += ok
                reason = reason or usage_reason
        except RateLimitedError:
            reason = RATE_LIMITED
        except BudgetExhaustedError:
            reason = reason or BUDGET_EXHAUSTED
        return RunResult(
            # Three signals are expected; audit events are not built, so coverage is partial.
            coverage=CoverageReport(
                expected_sources=len(SIGNALS), answered_sources=answered, partial=True
            ),
            freshness=FreshnessReport(lag_ms=None, watermark=watermark, observed_at=now),
            watermark=watermark,
            reason=reason,
        )

    async def _usage(
        self,
        ctx: RunContext,
        token: Any,
        budget: Budget,
        org: str,
        domain_id: str,
        connector_id: str,
        now: datetime,
    ) -> tuple[str | None, datetime | None, bool]:
        """Emit complete past days newer than the watermark; return (reason, watermark, ok)."""
        result = await read_metrics(ctx.http, token, budget, org)
        if result.reason is not None:
            return result.reason, None, False
        today = now.astimezone(UTC).date()
        first: date | None = ctx.since.astimezone(UTC).date() if ctx.since else None
        watermark: datetime | None = None
        for day in sorted(result.days):
            # The current day is still filling; a day before the watermark was already emitted.
            if day >= today or (first is not None and day < first):
                continue
            try:
                report = day_report(
                    day, result.days[day], connector_id=connector_id, domain_id=domain_id, now=now
                )
            except ContentGuardError:
                return OUTPUT_REJECTED, watermark, False
            await ctx.usage.emit(report)
            watermark = datetime(day.year, day.month, day.day, tzinfo=UTC) + timedelta(days=1)
        return None, watermark, True
