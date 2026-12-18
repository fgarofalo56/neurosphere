"""Response models of the budget status routes (PRP-115 item 3).

Money is a decimal string everywhere (never a float); a projection carries its label and the days of
data used; a known lower bound says so. ``can_propose`` is computed from the caller's scope so the
page can offer "Propose cap change" without guessing; it grants nothing (the proposal route checks
``action.propose`` again).
"""

from __future__ import annotations

from typing import Annotated

from neurosphere_core.finops.budget_eval import BudgetStatus
from pydantic import BaseModel, ConfigDict, Field

__all__ = ["BudgetStatusPage", "BudgetStatusView"]


class BudgetStatusView(BudgetStatus):
    """The shared evaluation plus what the caller may do with it."""

    can_propose: bool = False
    #: ``true`` on Government: the gateway is advisory-only there, so a proposal is not applied.
    gateway_advisory_only: bool = False
    cloud: str


class BudgetStatusPage(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    items: Annotated[tuple[BudgetStatusView, ...], Field(max_length=100)]
    next_cursor: str | None = None
    #: ``true`` when more budgets are stored than one scan reads; the list is then partial.
    truncated: bool = False
