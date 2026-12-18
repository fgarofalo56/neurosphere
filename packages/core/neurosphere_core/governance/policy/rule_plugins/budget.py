"""Plugin for the ``budget`` rule kind (PRP-115 item 4): ``build(ctx)`` for ``discover``.

Builds the ledger reader and the budget source from ``ctx.cosmos_client`` (the database name is
``NS_STORE_DATABASE``, default ``neurosphere``, the setting the worker and the API read). With no
client (memory backend, or Cosmos not configured) it returns ``None`` and the registry reports
``budget`` as ``evaluator_unavailable``. The Azure-backed stores are imported inside ``build`` so
importing this module never pulls in the SDK.
"""

from __future__ import annotations

import os
from typing import Any, Final

from neurosphere_contracts.admin.v1.budget import SpendBudget

from neurosphere_core.finops.budget_eval.policy_rule import BudgetRuleEvaluator
from neurosphere_core.governance.policy.rules.base import RuleBuildContext, RuleEvaluator

__all__ = ["build"]

_DATABASE_ENV: Final = "NS_STORE_DATABASE"
_DEFAULT_DATABASE: Final = "neurosphere"
_LEDGER_CONTAINER: Final = "cost-ledger"
_BUDGET_KIND: Final = "budget"


def build(ctx: RuleBuildContext) -> RuleEvaluator | None:
    client: Any = ctx.cosmos_client
    if client is None:
        return None
    from neurosphere_core.admin import CosmosAdminConfigRepository
    from neurosphere_core.ledger.cosmos import CosmosLedgerStore
    from neurosphere_core.ledger.service import StoreLedgerReader

    database = os.environ.get(_DATABASE_ENV, "").strip() or _DEFAULT_DATABASE
    repository = CosmosAdminConfigRepository.from_client(
        client,
        database=database,
        cloud=ctx.cloud,  # type: ignore[arg-type]
    )
    ledger = StoreLedgerReader(
        CosmosLedgerStore(
            client.get_database_client(database).get_container_client(_LEDGER_CONTAINER)
        )
    )

    async def budgets(customer_id: str, budget_id: str) -> SpendBudget | None:
        document = await repository.get(customer_id, _BUDGET_KIND, budget_id)
        if document is None or document.status == "retired":
            return None
        return document.body if isinstance(document.body, SpendBudget) else None

    return BudgetRuleEvaluator(budgets, ledger)
