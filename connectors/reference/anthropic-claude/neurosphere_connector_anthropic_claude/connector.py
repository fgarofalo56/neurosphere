"""The Anthropic Claude estate connector (PRP-125). Read-only, api.anthropic.com, Commercial only.

Per run, each behind its own setting:

* usage and cost: daily aggregates by model from the Usage and Cost Analytics API (beta);
* inventory: workspaces and API keys as observed drafts (Console organizations only);
* Claude Code: daily organization-level aggregates from the Claude Code Analytics API;
* compliance (opt-in, off unless ``compliance_enabled`` is true): daily Activity Feed counts.

Day signals share one resume watermark: the run returns the earliest day every enabled day signal
has completed, so a lagging or failed signal is read again next run (reports have stable ids and
are re-put, never duplicated). A failed signal emits nothing for the day it failed on and never
reports zero. Nothing here calls a write endpoint, holds a store client or keeps the key: the
credential is resolved per run through the broker and is a ``SecretValue``.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any, Final

from neurosphere_connector import EstateConnector, RunContext, RunResult
from neurosphere_connector.health import CoverageReport, FreshnessReport
from neurosphere_connector.vault import SecretValue
from neurosphere_contracts.connectors.v1.connector_manifest import ConnectorManifest
from neurosphere_core.errors import (
    CapabilityUnavailableError,
    DependencyTransientError,
    RateLimitedError,
)

from neurosphere_connector_anthropic_claude import analytics, claude_code, compliance
from neurosphere_connector_anthropic_claude.client import Budget, BudgetExhaustedError
from neurosphere_connector_anthropic_claude.guard import ContentGuardError
from neurosphere_connector_anthropic_claude.hosts import cloud_of
from neurosphere_connector_anthropic_claude.inventory import collect_inventory
from neurosphere_connector_anthropic_claude.reports import Metric, day_reports
from neurosphere_connector_anthropic_claude.signals import CONTENT, SIGNALS

__all__ = [
    "CREDENTIAL_NAME",
    "EARLIEST_DAY",
    "INITIAL_LOOKBACK_DAYS",
    "MAX_DAYS_PER_RUN",
    "MAX_REQUESTS_PER_RUN",
    "AnthropicClaudeConnector",
]

CREDENTIAL_UNAVAILABLE: Final = "connector_credential_unavailable"
CLOUD_UNSUPPORTED: Final = "connector_cloud_unsupported"
RATE_LIMITED: Final = "rate_limited"
BUDGET_EXHAUSTED: Final = "run_budget_exhausted"
OUTPUT_REJECTED: Final = "anthropic_output_rejected"
CREDENTIAL_NAME: Final = "primary"
MAX_REQUESTS_PER_RUN: Final = 200
MAX_DAYS_PER_RUN: Final = 7
INITIAL_LOOKBACK_DAYS: Final = 7
#: The analytics API accepts no ``starting_at`` before this day (verification file).
EARLIEST_DAY: Final = date(2026, 1, 1)
#: Claude Code data appears "with up to a 1-hour delay"; activities within a minute.
CODE_DELAY: Final = timedelta(hours=1)
FEED_DELAY: Final = timedelta(minutes=5)


def _setting(ctx: RunContext, key: str) -> Any:
    raw: Any = ctx.config.settings.get(key)
    return getattr(raw, "root", raw)


def _midnight(day: date) -> datetime:
    return datetime.combine(day, time.min, tzinfo=UTC)


@dataclass(slots=True)
class _Run:
    ctx: RunContext
    key: SecretValue
    budget: Budget
    domain_id: str
    connector_id: str
    now: datetime
    first: date
    end: date
    answered: int = 0
    reason: str | None = None
    #: Per day signal: every day before it is done (None: no progress at all).
    progress: list[date | None] | None = None

    def fail(self, reason: str | None) -> None:
        self.reason = self.reason or reason

    def done(self, until: date | None) -> None:
        if self.progress is None:
            self.progress = []
        self.progress.append(until)

    async def emit(
        self, signal: str, source: Any, day: date, metrics: list[Metric], per_user: bool
    ) -> None:
        for report in day_reports(
            signal=signal,
            source_system=source,
            day=day,
            metrics=metrics,
            connector_id=self.connector_id,
            domain_id=self.domain_id,
            now=self.now,
            per_user_available=per_user,
        ):
            await self.ctx.usage.emit(report)


class AnthropicClaudeConnector(EstateConnector):
    def __init__(self, manifest: ConnectorManifest) -> None:
        super().__init__()
        self._manifest = manifest

    @property
    def manifest(self) -> ConnectorManifest:
        return self._manifest

    async def collect(self, ctx: RunContext) -> RunResult:
        domain_id = ctx.config.domain_ids[0].root
        # Government is refused before any request: no Government availability is documented.
        if cloud_of(domain_id) != "commercial":
            return RunResult(reason=CLOUD_UNSUPPORTED)
        credential = ctx.config.credential
        if credential is None or credential.kind != "key_vault_secret":
            return RunResult(reason=CREDENTIAL_UNAVAILABLE)
        try:
            key = await ctx.credentials.get(CREDENTIAL_NAME)
        except (CapabilityUnavailableError, DependencyTransientError):
            return RunResult(reason=CREDENTIAL_UNAVAILABLE)

        now = ctx.clock()
        today = now.astimezone(UTC).date()
        first = (
            ctx.since.astimezone(UTC).date()
            if ctx.since is not None
            else today - timedelta(days=INITIAL_LOOKBACK_DAYS)
        )
        first = max(first, EARLIEST_DAY, today - timedelta(days=364))
        run = _Run(
            ctx=ctx,
            key=key,
            budget=Budget(MAX_REQUESTS_PER_RUN),
            domain_id=domain_id,
            connector_id=ctx.config.connector_id.root,
            now=now,
            first=first,
            end=min(today, first + timedelta(days=MAX_DAYS_PER_RUN)),
        )
        steps: list[Callable[[_Run], Awaitable[None]]] = []
        if _setting(ctx, "usage_enabled") is not False:
            steps.append(_usage)
        if _setting(ctx, "cost_enabled") is not False:
            steps.append(_cost)
        if _setting(ctx, "inventory_enabled") is not False:
            steps.append(_inventory)
        if _setting(ctx, "claude_code_enabled") is not False:
            steps.append(_claude_code)
        if _setting(ctx, "compliance_enabled") is True:
            steps.append(_compliance)
        interrupted = True
        try:
            for step in steps:
                await step(run)
            interrupted = False
        except RateLimitedError:
            run.reason = RATE_LIMITED
        except BudgetExhaustedError:
            run.fail(BUDGET_EXHAUSTED)
        except ContentGuardError:
            run.fail(OUTPUT_REJECTED)
        # A run cut short keeps the old watermark: a signal it never reached must not be skipped.
        watermark = None if interrupted else _watermark(run)
        return RunResult(
            coverage=CoverageReport(
                # Every signal but content is expected; the not-built ones never answer.
                expected_sources=sum(1 for s in SIGNALS if s.name != CONTENT),
                answered_sources=run.answered,
                partial=True,
            ),
            freshness=FreshnessReport(lag_ms=None, watermark=watermark, observed_at=now),
            watermark=watermark,
            reason=run.reason,
        )


def _watermark(run: _Run) -> datetime | None:
    """The earliest completed day of every day signal; None (keep the old one) when any made no
    progress or when no day signal ran."""
    if not run.progress or any(p is None for p in run.progress):
        return None
    return _midnight(min(p for p in run.progress if p is not None))


async def _usage(run: _Run) -> None:
    if run.first >= run.end:
        run.answered += 1  # nothing new to read is not a failure
        run.done(run.first)
        return
    result = await analytics.read_usage(run.ctx.http, run.key, run.budget, run.first, run.end)
    if result.reason is not None:
        run.fail(result.reason)
        run.done(None)
        return
    # per_user=True means the vendor can group by actor (the schema's meaning). This connector
    # never asks for that grouping and stores no per-person figure (GD-3); the same for cost.
    for day in sorted(result.usage):
        metrics = analytics.usage_metrics(result.usage[day])
        await run.emit("usage", "anthropic_claude", day, metrics, per_user=True)
    run.answered += 1
    run.done(result.complete_until)


async def _cost(run: _Run) -> None:
    if run.first >= run.end:
        run.answered += 1
        run.done(run.first)
        return
    result = await analytics.read_cost(run.ctx.http, run.key, run.budget, run.first, run.end)
    if result.reason is not None:
        run.fail(result.reason)
        run.done(None)
        return
    for day in sorted(result.cost_cents):
        metrics = analytics.cost_metrics(result.cost_cents[day])
        await run.emit("cost", "anthropic_claude", day, metrics, per_user=True)
    run.answered += 1
    run.done(result.complete_until)


async def _inventory(run: _Run) -> None:
    result = await collect_inventory(
        run.ctx.http,
        run.key,
        run.budget,
        run.ctx.inventory,
        run.ctx.pseudonymize,
        run.connector_id,
    )
    if result.reason is not None:
        run.fail(result.reason)
        return
    run.answered += 1


async def _days(
    run: _Run, delay: timedelta, read_one: Callable[[date], Awaitable[str | None]]
) -> None:
    """Read whole days in order until one fails or is not yet final; record the progress."""
    day = run.first
    failed = False
    while day < run.end and _midnight(day) + timedelta(days=1) + delay <= run.now:
        reason = await read_one(day)
        if reason is not None:
            run.fail(reason)
            failed = True
            break
        day += timedelta(days=1)
    if not failed:
        run.answered += 1
    run.done(None if failed and day == run.first else day)


async def _claude_code(run: _Run) -> None:
    async def one(day: date) -> str | None:
        result = await claude_code.read_day(
            run.ctx.http, run.key, run.budget, day, run.ctx.pseudonymize
        )
        # No record is "unknown" (no Console-authenticated use, or another organization type),
        # never zero, so nothing is emitted for it.
        if result.reason is None and result.records:
            await run.emit("claude-code", "claude_code", day, result.metrics(), per_user=True)
        return result.reason

    await _days(run, CODE_DELAY, one)


async def _compliance(run: _Run) -> None:
    async def one(day: date) -> str | None:
        result = await compliance.read_day(
            run.ctx.http, run.key, run.budget, day, run.ctx.pseudonymize
        )
        if result.reason is None and result.by_type:
            await run.emit("activity", "anthropic_claude", day, result.metrics(), per_user=True)
        return result.reason

    await _days(run, FEED_DELAY, one)
