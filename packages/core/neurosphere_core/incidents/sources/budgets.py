"""Budget-threshold source (PRP-115 evaluation, read only).

The injected :data:`BudgetStatusReader` returns the evaluated statuses of the rule's domain
(the worker evaluates the stored budgets against the cost ledger with
``neurosphere_core.finops.budget_eval.evaluate_budget``). One signal per budget whose highest
crossed threshold is set: subject the budget, evidence the budget id, severity by the threshold
(100 % or more ``critical``, 80 % or more ``high``, else ``medium``). No amount, currency or
percentage leaves the status. The dedup key is the budget, the period start and the threshold,
so a crossing is one signal per period and a higher threshold is a repeat.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping, Sequence
from datetime import UTC, datetime
from typing import Any

from neurosphere_core.finops.budget_eval.status import BudgetStatus
from neurosphere_core.incidents.models import AlertRule
from neurosphere_core.incidents.sources.base import (
    MAX_SIGNALS_PER_RULE,
    SourceRead,
    make_signal,
)

__all__ = ["BudgetSource", "BudgetStatusReader", "budget_canonical_id"]

BudgetStatusReader = Callable[[str, str, datetime], Awaitable[Sequence[BudgetStatus]]]
"""``(customer_id, domain_id, now)`` -> evaluated statuses of that domain's budgets."""


def budget_canonical_id(cloud: str, customer_id: str, budget_id: str) -> str:
    """The id PRP-115's budget events use for a budget subject."""
    return f"{cloud}:{customer_id}:finops:budget:{budget_id}"


def _severity(threshold: int) -> str:
    if threshold >= 100:
        return "critical"
    if threshold >= 80:
        return "high"
    return "medium"


class BudgetSource:
    @property
    def source(self) -> str:
        return "budget_threshold"

    def __init__(self, statuses: BudgetStatusReader) -> None:
        self._statuses = statuses

    async def read(self, rule: AlertRule, now: datetime, state: Mapping[str, Any]) -> SourceRead:
        result = SourceRead()
        cloud, customer = rule.cloud.root, rule.customer_id.root
        for status in list(await self._statuses(customer, rule.domain_id.root, now)):
            if status.state != "ok" or not status.crossed:
                continue
            top = max(status.crossed)
            start = status.period_start.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
            signal = make_signal(
                rule,
                cloud=cloud,
                customer_id=customer,
                domain_id=status.domain_id,
                subject_id=budget_canonical_id(cloud, customer, status.budget_id),
                severity=_severity(top),
                observed_at=now,
                dedup_key=f"budget:{status.budget_id}:{start}:{top}",
                evidence=[("budget", status.budget_id)],
            )
            if signal is None:
                result.dropped += 1
                continue
            result.signals.append(signal)
            if len(result.signals) >= MAX_SIGNALS_PER_RULE:
                result.truncated = True
                break
        return result
