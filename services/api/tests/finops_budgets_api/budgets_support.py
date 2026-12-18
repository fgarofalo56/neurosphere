"""Harness for the budget status API tests (PRP-115): the PRP-06 authz harness, an in-memory
admin config store with budgets, an in-memory ledger and a fixed evaluation clock. No network."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, cast

import authz.authz_helpers as helpers  # pyright: ignore[reportMissingImports]
from neurosphere_api.admin.platform.service import PlatformAdminPlane
from neurosphere_api.finops.budgets import PREFIX, build_router
from neurosphere_api.finops.dependencies import get_clock, get_ledger_store
from neurosphere_core.admin import InMemoryAdminConfigRepository
from neurosphere_core.admin.platform import PlatformAdmin
from neurosphere_core.admin.platform.budgets import BudgetAdmin
from neurosphere_core.admin.platform.domains import DomainRegistry
from neurosphere_core.auth.scope import Role
from neurosphere_core.ledger import CostLedger, InMemoryLedgerStore, Observation

ALICE: str = helpers.ALICE
BOB: str = helpers.BOB
CAROL: str = helpers.CAROL
CUSTOMER: str = helpers.CUSTOMER
FINANCE: str = helpers.FINANCE
OPERATIONS: str = helpers.OPERATIONS
OTHER_CUSTOMER_FINANCE: str = helpers.OTHER_CUSTOMER_FINANCE
NOW = datetime(2026, 10, 20, 12, 0, tzinfo=UTC)
PRINCIPAL: str = helpers.principal_id_for(helpers.ALICE)


def budget_body(budget_id: str, domain: str, **over: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "schema_version": "1.0.0",
        "budget_id": budget_id,
        "domain_id": domain,
        "period": "monthly",
        "amount": "1000",
        "currency": "USD",
        "thresholds_percent": [50, 80, 100],
    }
    body.update(over)
    return body


def observation(doc: str, amount: str, domain: str) -> Observation:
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
    )


@dataclass
class Api:
    h: Any
    repo: InMemoryAdminConfigRepository
    ledger_store: InMemoryLedgerStore

    def get(self, who: str | None, path: str, **params: Any) -> Any:
        headers = self.h.auth(who) if who else {}
        return self.h.client.get(f"{PREFIX}{path}", params=params or None, headers=headers)

    def post(self, who: str | None, path: str, body: dict[str, Any]) -> Any:
        headers = self.h.auth(who) if who else {}
        return self.h.client.post(f"{PREFIX}{path}", json=body, headers=headers)


def make_api(
    *,
    budgets: dict[str, dict[str, Any]] | None = None,
    spend: dict[str, str] | None = None,
    extra_policies: tuple[Any, ...] = (),
    configured: bool = True,
    denials: Any = None,
) -> Api:
    """``budgets``: id to body. ``spend``: domain to amount recorded in the ledger."""
    h = helpers.harness(
        helpers.policy(ALICE, helpers.role(Role.VIEWER, FINANCE)),
        helpers.policy(BOB, helpers.role(Role.VIEWER, OPERATIONS)),
        helpers.policy(CAROL, helpers.role(Role.ANALYST, FINANCE)),
        *extra_policies,
        routers={PREFIX: build_router()},
        denials=denials,
    )
    repo = InMemoryAdminConfigRepository(cloud="commercial")
    registry = DomainRegistry(repo)
    admin = PlatformAdmin(
        domains=cast(Any, None),
        registry=registry,
        budgets=BudgetAdmin(repo, registry),
        price_sheets=cast(Any, None),
        review_policy=cast(Any, None),
    )
    store = InMemoryLedgerStore()

    async def seed() -> None:
        for budget_id, body in (budgets or {}).items():
            await repo.create(CUSTOMER, "budget", budget_id, body, updated_by=PRINCIPAL)
        ledger = CostLedger(store)
        for index, (domain, amount) in enumerate((spend or {}).items()):
            await ledger.record(
                CUSTOMER, f"req-{index}", "tokens", observation(str(index), amount, domain)
            )

    asyncio.run(seed())
    if configured:
        h.app.state.admin_platform = PlatformAdminPlane(admin=admin, audit=lambda: None)
        h.app.dependency_overrides[get_ledger_store] = lambda: store
    h.app.dependency_overrides[get_clock] = lambda: lambda: NOW
    return Api(h=h, repo=repo, ledger_store=store)
