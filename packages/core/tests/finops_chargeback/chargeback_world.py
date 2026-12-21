"""Synthetic ledger entries for the chargeback tests. Amounts are not real prices."""

from __future__ import annotations

import hashlib
from datetime import UTC, date, datetime
from decimal import Decimal

from neurosphere_core.ledger import LedgerEntry, Observation, TimeWindow
from neurosphere_core.ledger.fold import fold_entry

CUSTOMER = "cust-cb"
DOMAIN = "commercial:cust-cb:finance"
OTHER_DOMAIN = "commercial:cust-cb:other"
T0 = datetime(2026, 10, 10, 12, 0, tzinfo=UTC)
WINDOW = TimeWindow(datetime(2026, 10, 1, tzinfo=UTC), datetime(2026, 11, 1, tzinfo=UTC))
TODAY = date(2026, 12, 1)


def _doc(tag: str) -> str:
    return hashlib.sha256(f"doc-{tag}".encode()).hexdigest()


def entry(
    tag: str,
    *,
    amount: str | None = "1.00",
    currency: str | None = "USD",
    kind: str = "estimated",
    cost_center: str | None = None,
    domain: str | None = DOMAIN,
    customer: str = CUSTOMER,
    period_end: date | None = None,
    unresolved: bool = False,
    at: datetime = T0,
) -> LedgerEntry:
    billing = kind == "invoiced"
    obs = Observation(
        observation_kind="billing" if billing else "gateway",
        doc_id=_doc(tag),
        kind=kind,  # type: ignore[arg-type]
        amount=None if amount is None else Decimal(amount),
        currency=currency if amount is not None else None,
        price_version_id=None if (billing or unresolved) else "pv-1",
        price_unresolved=unresolved,
        observed_at=at,
        period_end=period_end,
        cloud="commercial",
        source_id="src-1",
        domain_id=domain,
        cost_center=cost_center,
    )
    return fold_entry(customer, f"req-{tag}", "model_inference", [obs])
