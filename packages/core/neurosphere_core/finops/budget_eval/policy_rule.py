"""The ``budget`` policy rule (PRP-115 item 4): a budget at or past a percentage of its limit.

Parameters (PRP-99 ``BudgetRuleParams``): ``budget_record_id`` (the budget id),
``threshold_percent`` and ``on_breach`` (``alert`` or ``propose_cap_change``).

The rule reads, never writes. It evaluates the budget with the same function the worker and the
status routes use. A budget in a domain the run is not evaluating (``RuleContext.domain_ids``,
which is inside the run's derived scope) yields nothing: the scope is never widened. An unknown
budget, a retired one, one in the wrong customer, a ``not_evaluable`` or ``no_data`` status yields
no finding (unknown is not a breach, and a stale violation is then resolved by the engine).
Violation evidence is ids and numbers: the budget id, the period start and the percent.

``on_breach: propose_cap_change`` only tags the finding with the category ``propose_cap_change`` so
a reviewer can see the policy wants a proposal. A proposal is a person's action through the action
service; this module imports nothing from ``neurosphere_core.actions`` and drafts nothing.

When the period rolls over the new period starts at zero, the percent falls below the threshold,
the rule reports no finding and the engine resolves the violation.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from decimal import Decimal
from typing import Final

from neurosphere_contracts.admin.v1.budget import SpendBudget
from neurosphere_contracts.policy.v1.policy_definition import (
    BudgetRuleParams,
    PolicyDefinition,
    PolicyRule,
)

from neurosphere_core.finops.budget_eval.evaluate import evaluate_budget
from neurosphere_core.governance.policy.rules.base import (
    FindingEvidence,
    RuleContext,
    RuleOutcome,
    params_as,
)
from neurosphere_core.governance.policy.rules.scan import FindingCollector
from neurosphere_core.ledger.totals import LedgerReader

__all__ = ["KIND", "BudgetRuleEvaluator", "BudgetSource"]

KIND: Final = "budget"
EVIDENCE_CLASS: Final = "budget_threshold"
PROPOSE_CATEGORY: Final = "propose_cap_change"

BudgetSource = Callable[[str, str], Awaitable[SpendBudget | None]]
"""``(customer_id, budget_id)`` to the stored, active budget, or ``None``."""


class BudgetRuleEvaluator:
    def __init__(self, budgets: BudgetSource, ledger: LedgerReader) -> None:
        self._budgets = budgets
        self._ledger = ledger

    @property
    def kind(self) -> str:
        return KIND

    async def evaluate(
        self, ctx: RuleContext, policy: PolicyDefinition, rule: PolicyRule
    ) -> RuleOutcome:
        params = params_as(rule, BudgetRuleParams, KIND)
        out = FindingCollector(KIND)
        if not ctx.budget.take(1):
            return out.outcome(ctx)
        customer = ctx.scope.customer_id
        budget = await self._budgets(customer, params.budget_record_id.root)
        if budget is None or budget.domain_id.root not in ctx.domain_ids:
            return out.outcome(ctx)
        status = await evaluate_budget(budget, self._ledger, customer, ctx.now)
        if status.state != "ok" or status.percent is None:
            return out.outcome(ctx)
        percent = Decimal(status.percent)
        if percent < Decimal(params.threshold_percent):
            return out.outcome(ctx)
        start = status.period_start.strftime("%Y%m%d")
        out.add(
            subject_id=f"{ctx.scope.cloud}:{customer}:finops:budget:{status.budget_id}",
            subject_type="budget",
            domain_id=status.domain_id,
            evidence_class=EVIDENCE_CLASS,
            evidence=(
                FindingEvidence(
                    kind="budget_status", ref=f"{status.budget_id}:{start}:{status.percent}"
                ),
            ),
            counts={
                "percent_floor": int(percent),
                "threshold_percent": params.threshold_percent,
            },
            categories=(PROPOSE_CATEGORY,) if params.on_breach == "propose_cap_change" else (),
        )
        return out.outcome(ctx)
