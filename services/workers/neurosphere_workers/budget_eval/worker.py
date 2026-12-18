"""The ``budget_eval`` tick (PRP-115 item 2): evaluate every stored budget and announce crossings.

Each tick lists the customer's budgets, evaluates each against the cost ledger
(``neurosphere_core.finops.budget_eval``) and publishes events through the PRP-107 publisher:

* ``budget_threshold_crossed`` once per (budget, period start, threshold);
* ``budget_projection_exceeds_limit`` once per (budget, period start);
* ``budget_not_evaluable`` once per (budget, period start, reason).

"Already announced" is the outbox dedup key with a window of one full period (PRP-107 keeps a row
at least as long as its window, issue 571), so a second tick or a restart publishes nothing new
and a rolled-over period starts new keys. There is no status container.

This role ALERTS ONLY. It never imports the action service and never drafts, confirms or applies
anything: a cap change is a person's proposal (``POST .../cutoff-proposal``), approved by a second
person. A static test pins that the package imports nothing from ``neurosphere_core.actions``.

Failure: a malformed stored budget or a failing evaluation is logged by reason code (never a
document or an amount) and skipped; the rest of the tick continues. A failing publish is logged
and retried on the next tick (the dedup key makes the retry safe).
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Final, Protocol
from urllib.parse import urlencode

from neurosphere_contracts.actions.v1.target_ref import TargetRef
from neurosphere_contracts.admin.v1.budget import SpendBudget
from neurosphere_core.finops.budget_eval import BudgetStatus, evaluate_budget
from neurosphere_core.ledger.totals import LedgerReader
from neurosphere_core.notifications.models import NotificationEvent

__all__ = [
    "BUDGET_INVALID",
    "BUDGET_STORE_UNAVAILABLE",
    "EVALUATION_FAILED",
    "PUBLISH_FAILED",
    "ROLE_NAME",
    "BudgetEvalWorker",
    "TickReport",
]

ROLE_NAME: Final = "budget_eval"
BUDGET_STORE_UNAVAILABLE: Final = "budget_store_unavailable"
BUDGET_INVALID: Final = "budget_invalid"
EVALUATION_FAILED: Final = "budget_evaluation_failed"
PUBLISH_FAILED: Final = "budget_publish_failed"
MAX_BUDGETS: Final = 1000
_SOURCE: Final = "finops"
_BUDGETS_PAGE: Final = "/admin/pricing"

_LOG: Final = logging.getLogger("neurosphere.workers.budget_eval")
Clock = Callable[[], datetime]
BudgetSource = Callable[[], Awaitable[Sequence[Any]]]


class Publisher(Protocol):
    async def publish(self, event: NotificationEvent) -> Any: ...


def _utc_now() -> datetime:
    return datetime.now(UTC)


@dataclass(slots=True)
class TickReport:
    at: datetime
    budgets: int = 0
    skipped: int = 0
    failed: int = 0
    published: int = 0
    reasons: list[str] = field(default_factory=list)


class BudgetEvalWorker:
    def __init__(
        self,
        budgets: BudgetSource,
        ledger: LedgerReader,
        publisher: Publisher,
        *,
        customer_id: str,
        cloud: str,
        clock: Clock = _utc_now,
    ) -> None:
        self._budgets = budgets
        self._ledger = ledger
        self._publisher = publisher
        self._customer = customer_id
        self._cloud = cloud
        self._clock = clock
        self.last_report: TickReport | None = None

    async def tick(self) -> TickReport:
        now = self._clock()
        report = TickReport(at=now)
        try:
            stored = list(await self._budgets())[:MAX_BUDGETS]
        except Exception as exc:
            _LOG.warning(
                "budgets not read",
                extra={
                    "event": "budget_eval.store_unavailable",
                    "reason": BUDGET_STORE_UNAVAILABLE,
                    "error": type(exc).__name__,
                },
            )
            report.failed += 1
            report.reasons.append(BUDGET_STORE_UNAVAILABLE)
            self.last_report = report
            return report
        for item in stored:
            if not isinstance(item, SpendBudget):
                report.skipped += 1
                report.reasons.append(BUDGET_INVALID)
                _LOG.warning(
                    "stored budget skipped",
                    extra={"event": "budget_eval.skipped", "reason": BUDGET_INVALID},
                )
                continue
            report.budgets += 1
            await self._one(item, now, report)
        self.last_report = report
        return report

    async def _one(self, budget: SpendBudget, now: datetime, report: TickReport) -> None:
        try:
            status = await evaluate_budget(budget, self._ledger, self._customer, now)
        except Exception as exc:
            report.failed += 1
            report.reasons.append(EVALUATION_FAILED)
            _LOG.warning(
                "budget evaluation failed",
                extra={
                    "event": "budget_eval.failed",
                    "reason": EVALUATION_FAILED,
                    "error": type(exc).__name__,
                },
            )
            return
        for event in self._events(status, now):
            try:
                created = await self._publisher.publish(event)
            except Exception as exc:
                report.failed += 1
                report.reasons.append(PUBLISH_FAILED)
                _LOG.warning(
                    "budget event not queued",
                    extra={
                        "event": "budget_eval.publish_failed",
                        "reason": PUBLISH_FAILED,
                        "error": type(exc).__name__,
                    },
                )
                continue
            report.published += len(created) if created is not None else 0

    def _events(self, status: BudgetStatus, now: datetime) -> list[NotificationEvent]:
        start = status.period_start.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
        window = max(int((status.period_end - status.period_start).total_seconds()), 1)
        correlation = f"budget-eval.{now.astimezone(UTC):%Y%m%dT%H%M%S%f}"
        subject = TargetRef(
            canonical_id=f"{self._cloud}:{self._customer}:{_SOURCE}:budget:{status.budget_id}",
            entity_type="budget",
        )

        def make(
            event_class: str, key: str, title: str, severity: str, extra: dict[str, str]
        ) -> NotificationEvent:
            query = {"domain_id": status.domain_id, "budget_id": status.budget_id, **extra}
            return NotificationEvent(
                event_class=event_class,
                customer_id=self._customer,
                cloud=self._cloud,
                domain_id=status.domain_id,
                subject=subject,
                title=title,
                severity=severity,
                link=f"{_BUDGETS_PAGE}?{urlencode(query)}",
                correlation_id=correlation,
                dedup_key=f"budget:{status.budget_id}:{start}:{key}",
                dedup_window_seconds=window,
            )

        if status.state == "not_evaluable":
            reason = status.reason or "unknown"
            return [
                make(
                    "budget_not_evaluable",
                    f"not_evaluable:{reason}",
                    f"Budget {status.budget_id} cannot be evaluated ({reason})",
                    "low",
                    {"reason": reason},
                )
            ]
        if status.state != "ok":
            return []
        events: list[NotificationEvent] = []
        figures = _figures(status)
        for threshold in status.crossed:
            cutoff = threshold == status.cutoff_threshold
            events.append(
                make(
                    "budget_threshold_crossed",
                    str(threshold),
                    f"Budget {status.budget_id} reached {threshold}% ({figures})",
                    "high" if cutoff else "medium",
                    {
                        "threshold": str(threshold),
                        "period": status.period,
                        "percent": status.percent or "",
                        **({"lower_bound": "true"} if status.lower_bound else {}),
                    },
                )
            )
        if status.projected_exceeds_limit:
            events.append(
                make(
                    "budget_projection_exceeds_limit",
                    "projection",
                    f"Budget {status.budget_id} run-rate projection exceeds the limit ({figures})",
                    "medium",
                    {"period": status.period},
                )
            )
        return events


def _figures(status: BudgetStatus) -> str:
    prefix = "at least " if status.lower_bound else ""
    return f"{prefix}{status.spent} of {status.limit} {status.currency}, {status.percent}%"
