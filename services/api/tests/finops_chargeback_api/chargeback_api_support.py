"""Harness for the PRP-134 chargeback route tests: the factory app (every registered router), the
PRP-06 dev-issuer authz harness, an in-memory ledger and the in-memory audit repository. Synthetic
``contoso`` ids only."""

from __future__ import annotations

import asyncio
import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from authz.authz_helpers import (  # pyright: ignore[reportMissingImports]
    FINANCE,
    OPERATIONS,
    policy,
    role,
)
from neurosphere_api.finops.dependencies import get_clock
from neurosphere_core.auth.scope import Role
from neurosphere_core.ledger import InMemoryLedgerStore, LedgerEntry, Observation
from neurosphere_core.ledger.fold import fold_entry
from ui_adapters_api.adapter_support import (  # pyright: ignore[reportMissingImports]
    World,
    make_world,
)

BASE = "/api/v1/finops/chargeback"
CUSTOMER = "contoso"
VIEWER = "00000000-0000-4000-8000-0000000000c1"
ANALYST = "00000000-0000-4000-8000-0000000000c2"
AUDITOR = "00000000-0000-4000-8000-0000000000c3"
OUTSIDER = "00000000-0000-4000-8000-0000000000c4"
NOBODY = "00000000-0000-4000-8000-0000000000c5"
EXPIRED = "00000000-0000-4000-8000-0000000000c6"
ADMIN = "00000000-0000-4000-8000-0000000000c7"
GHOST_DOMAIN = "commercial:contoso:catalog:domain:ghost"
NOW = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
WINDOW_PARAMS = {"from": "2026-11-01", "to": "2026-11-30"}


def cost_path(domain: str, *, export: bool = False) -> str:
    return f"{BASE}/domains/{domain}/cost-centers" + ("/export" if export else "")


def ledger_entry(
    tag: str,
    *,
    domain: str | None = FINANCE,
    amount: str | None = "1.00",
    currency: str = "USD",
    kind: str = "estimated",
    cost_center: str | None = None,
    period_end: date | None = None,
    customer: str = CUSTOMER,
    at: datetime = datetime(2026, 11, 10, 12, 0, tzinfo=UTC),
) -> LedgerEntry:
    billing = kind == "invoiced"
    obs = Observation(
        observation_kind="billing" if billing else "gateway",
        doc_id=hashlib.sha256(f"api-{tag}".encode()).hexdigest(),
        kind=kind,  # type: ignore[arg-type]
        amount=None if amount is None else Decimal(amount),
        currency=currency if amount is not None else None,
        price_version_id=None if (billing or amount is None) else "pv-1",
        price_unresolved=amount is None,
        observed_at=at,
        period_end=period_end,
        cloud="commercial",
        source_id="src-1",
        domain_id=domain,
        cost_center=cost_center,
    )
    return fold_entry(customer, f"req-{tag}", "model_inference", [obs])


@dataclass
class ChargebackWorld:
    world: World
    ledger: InMemoryLedgerStore

    def add(self, *entries: LedgerEntry) -> None:
        async def run() -> None:
            for e in entries:
                assert await self.ledger.write_entry(e, None)

        asyncio.run(run())

    def get(self, who: str | None, path: str, **params: Any) -> Any:
        return self.world.h.client.get(
            path, headers=self.world.headers(who) if who else {}, params=params or None
        )

    def records(self, chain: str = "contoso.finance") -> list[Any]:
        return self.world.records(chain)

    def record_text(self, chain: str = "contoso.finance") -> str:
        return json.dumps([r.model_dump(mode="json") for r in self.records(chain)])

    def operations(self, chain: str = "contoso.finance") -> list[str]:
        return [str(r.operation) for r in self.records(chain)]


def build() -> ChargebackWorld:
    world = make_world()
    h = world.h
    for p in (
        policy(VIEWER, role(Role.VIEWER, FINANCE)),
        policy(ANALYST, role(Role.ANALYST, FINANCE)),
        policy(AUDITOR, role(Role.SECURITY_AUDITOR, FINANCE)),
        policy(OUTSIDER, role(Role.ANALYST, OPERATIONS)),
        policy(NOBODY),
        policy(EXPIRED, role(Role.ANALYST, FINANCE, expires_in=1)),
        policy(ADMIN, role(Role.ADMIN, FINANCE)),
    ):
        h.repo.put_principal(p)
    ledger = InMemoryLedgerStore()
    h.app.state.ledger_store = ledger
    h.app.dependency_overrides[get_clock] = lambda: lambda: NOW
    return ChargebackWorld(world, ledger)
