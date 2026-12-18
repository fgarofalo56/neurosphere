"""``BudgetStatus``: the result of evaluating one stored budget against the ledger."""

from __future__ import annotations

from datetime import datetime
from typing import Final, Literal

from pydantic import BaseModel, ConfigDict

__all__ = [
    "LEDGER_HAS_NO_TAGS",
    "PROJECTION_LABEL",
    "PROJECTION_MIN_DAYS",
    "BudgetStatus",
    "StatusState",
]

StatusState = Literal["ok", "no_data", "not_evaluable"]
LEDGER_HAS_NO_TAGS: Final = "ledger_has_no_tags"
PROJECTION_LABEL: Final = "run-rate projection"
PROJECTION_MIN_DAYS: Final = 7


class BudgetStatus(BaseModel):
    """Money is a decimal string, never a float. ``spent`` is a lower bound when ``lower_bound``."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    budget_id: str
    domain_id: str
    period: str
    period_start: datetime
    period_end: datetime
    currency: str
    limit: str
    state: StatusState
    reason: str | None = None
    spent: str | None = None
    lower_bound: bool = False
    percent: str | None = None
    coverage: float | None = None
    entry_count: int = 0
    unresolved_count: int = 0
    unknown_count: int = 0
    ignored_currencies: int = 0
    crossed: tuple[int, ...] = ()
    thresholds: tuple[int, ...] = ()
    cutoff_threshold: int | None = None
    cutoff_crossed: bool = False
    projected: str | None = None
    projection_label: str | None = None
    projection_days_of_data: int | None = None
    projected_exceeds_limit: bool = False
