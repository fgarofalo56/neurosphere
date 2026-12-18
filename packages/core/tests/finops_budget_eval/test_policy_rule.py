"""PRP-115 item 4: the ``budget`` rule reports a breach with evidence and clears on rollover."""

from __future__ import annotations

import ast
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import neurosphere_core.finops.budget_eval.policy_rule as rule_module
from neurosphere_contracts.admin.v1.budget import SpendBudget
from neurosphere_core.finops.budget_eval.policy_rule import BudgetRuleEvaluator
from neurosphere_core.governance.policy.rules import RuleBuildContext, RuleEvaluatorRegistry
from neurosphere_core.ledger import CostLedger, InMemoryLedgerStore, Observation
from neurosphere_core.ledger.service import StoreLedgerReader
from tests.governance_policy.rules.rules_helpers import (
    NOW,
    NS,
    context,
    dom,
    only_rule,
    policy,
)

PARAMS = {"budget_record_id": "bud-1", "threshold_percent": 80, "on_breach": "alert"}


def _budget(domain: str = "a", **overrides: Any) -> SpendBudget:
    body: dict[str, Any] = {
        "schema_version": "1.0.0",
        "budget_id": "bud-1",
        "domain_id": dom(domain),
        "period": "monthly",
        "amount": "1000",
        "currency": "USD",
        "thresholds_percent": [50, 80, 100],
    }
    body.update(overrides)
    return SpendBudget.model_validate(body)


async def _evaluator(
    amount: str, *, when: datetime = datetime(2026, 10, 5, tzinfo=UTC), stored: Any = "default"
) -> BudgetRuleEvaluator:
    store = InMemoryLedgerStore()
    await CostLedger(store).record(
        NS,
        "r1",
        "tokens",
        Observation(
            observation_kind="billing",
            doc_id="a" * 64,
            kind="invoiced",
            amount=Decimal(amount),
            currency="USD",
            observed_at=when,
            cloud="commercial",
            source_id="src-1",
            domain_id=dom("a"),
        ),
    )
    budget = _budget() if stored == "default" else stored
    calls: list[tuple[str, str]] = []

    async def source(customer: str, budget_id: str) -> SpendBudget | None:
        calls.append((customer, budget_id))
        return budget

    evaluator = BudgetRuleEvaluator(source, StoreLedgerReader(store))
    evaluator.calls = calls  # type: ignore[attr-defined]
    return evaluator


async def _run(
    evaluator: BudgetRuleEvaluator,
    params: dict[str, Any] = PARAMS,
    domains: tuple[str, ...] = (),
):
    definition = policy("budget", params)
    return await evaluator.evaluate(context(*domains), definition, only_rule(definition))


async def test_crossed_threshold_is_one_finding_with_budget_period_and_percent() -> None:
    outcome = await _run(await _evaluator("820.00"))
    (finding,) = outcome.findings
    assert finding.subject_type == "budget"
    assert finding.domain_id == dom("a")
    assert finding.evidence[0].kind == "budget_status"
    assert finding.evidence[0].ref == "bud-1:20261001:82.00"
    assert finding.counts == {"percent_floor": 82, "threshold_percent": 80}
    assert finding.categories == ()
    assert outcome.truncated is False


async def test_below_threshold_reports_nothing() -> None:
    assert (await _run(await _evaluator("799.00"))).findings == ()


async def test_period_rollover_clears_the_breach() -> None:
    evaluator = await _evaluator("820.00")
    assert (await _run(evaluator)).findings
    november = replace(context(), now=datetime(2026, 11, 2, tzinfo=UTC))
    definition = policy("budget", PARAMS)
    cleared = await evaluator.evaluate(november, definition, only_rule(definition))
    assert cleared.findings == ()


async def test_propose_cap_change_only_tags_the_finding() -> None:
    outcome = await _run(await _evaluator("820.00"), {**PARAMS, "on_breach": "propose_cap_change"})
    assert outcome.findings[0].categories == ("propose_cap_change",)


async def test_unknown_budget_and_budget_outside_the_run_domains_yield_nothing() -> None:
    assert (await _run(await _evaluator("820.00", stored=None))).findings == ()
    elsewhere = _budget("c")
    outcome = await _run(await _evaluator("820.00", stored=elsewhere), domains=("a", "b"))
    assert outcome.findings == ()


async def test_not_evaluable_and_no_data_are_not_breaches() -> None:
    tagged = _budget(tags_filter={"team": "x"})
    assert (await _run(await _evaluator("820.00", stored=tagged))).findings == ()
    eur = _budget(currency="EUR")
    assert (await _run(await _evaluator("820.00", stored=eur))).findings == ()


async def test_customer_comes_from_the_run_scope() -> None:
    evaluator = await _evaluator("820.00")
    await _run(evaluator)
    assert evaluator.calls == [(NS, "bud-1")]  # type: ignore[attr-defined]


def test_the_rule_module_never_imports_the_action_service() -> None:
    tree = ast.parse(Path(rule_module.__file__).read_text(encoding="utf-8"))
    names = [n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)]
    assert not [n for n in names if "actions" in n]


def test_plugin_declines_without_a_cosmos_client_and_is_discovered_by_the_registry() -> None:
    from neurosphere_core.catalog.repo import InMemoryCatalogRepository
    from tests.governance_policy.rules.rules_helpers import SCOPE, FakeSubjects, access_engine

    repo = InMemoryCatalogRepository()
    ctx = RuleBuildContext(
        catalog=repo,
        metrics=FakeSubjects(),
        access=access_engine(repo),
        cosmos_client=None,
        cloud="commercial",
        scope_provider=_Scopes(SCOPE),
        clock=lambda: NOW,
    )
    registry = RuleEvaluatorRegistry()
    registry.discover(ctx)
    assert registry.status("budget") == "evaluator_unavailable"
    assert registry.unavailable_reason("budget") == "unavailable_in_deployment"


class _Scopes:
    def __init__(self, scope: Any) -> None:
        self._scope = scope

    async def get(self) -> Any:
        return self._scope
