"""PRP-115: the budget's canonical domain id is the id the ledger stores (no mapping needed).

Ingestion (billing export, Azure Monitor poller, the sandbox generator) stamps
``Observation.domain_id`` with the canonical ``<cloud>:<customer>:<source>:domain:<slug>`` id,
the same format as ``SpendBudget.domain_id``. This runs the evaluator over a real in-memory
ledger so a format drift on either side fails here, not in production.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

from neurosphere_core.finops.budget_eval import evaluate_budget
from neurosphere_core.ledger import CostLedger, InMemoryLedgerStore, Observation
from neurosphere_core.ledger.service import StoreLedgerReader
from tests.finops_budget_eval.ledger_stub import at, budget

DOMAIN_A = "commercial:cust:main:domain:dom-a"
DOMAIN_B = "commercial:cust:main:domain:dom-b"


def _obs(doc: str, amount: str, domain: str, cost_center: str | None = None) -> Observation:
    return Observation(
        observation_kind="billing",
        doc_id=doc * 64,
        kind="invoiced",
        amount=Decimal(amount),
        currency="USD",
        observed_at=datetime(2026, 10, 5, tzinfo=UTC),
        cloud="commercial",
        source_id="src-1",
        domain_id=domain,
        cost_center=cost_center,
    )


async def test_budget_domain_id_matches_ledger_entries_and_excludes_other_domains() -> None:
    store = InMemoryLedgerStore()
    ledger = CostLedger(store)
    await ledger.record("cust", "r1", "tokens", _obs("a", "300.00", DOMAIN_A, "CC-1"))
    await ledger.record("cust", "r2", "tokens", _obs("b", "520.00", DOMAIN_A))
    await ledger.record("cust", "r3", "tokens", _obs("c", "999.00", DOMAIN_B))

    status = await evaluate_budget(budget(), StoreLedgerReader(store), "cust", at(20))
    assert status.state == "ok"
    assert status.spent == "820.00"
    assert status.crossed == (50, 80)

    narrowed = await evaluate_budget(
        budget(tags_filter={"cost_center": "CC-1"}), StoreLedgerReader(store), "cust", at(20)
    )
    assert narrowed.spent == "300.00"
