"""Wire models of the chargeback routes (PRP-134 item 2).

``ChargebackResponse`` IS a ``CostCenterReport`` (rows, totals, coverage, pending invoice, cap)
plus the domain, ``generated_at`` and the by-agent table. Amounts are plain decimal strings;
unknown is ``null``, never 0.

No ``from __future__ import annotations``: FastAPI inspects these models.
"""

from datetime import datetime
from typing import Literal

from neurosphere_core.finops.chargeback import CostCenterReport
from pydantic import BaseModel, ConfigDict

__all__ = ["AgentUsageRow", "AgentsTable", "ChargebackResponse"]

AgentsReason = Literal["aggregates_unconfigured", "aggregates_unavailable"]


class AgentUsageRow(BaseModel):
    """One agent's recorded usage in the window. ``cost`` is always ``null``: the aggregates keep
    cost per currency and kind for the domain, not per agent, so the cost of one agent is not
    measurable from them (see the table's ``basis``)."""

    model_config = ConfigDict(extra="forbid")

    agent_id: str
    event_count: int
    input_tokens: int | None
    output_tokens: int | None
    cost: None = None


class AgentsTable(BaseModel):
    model_config = ConfigDict(extra="forbid")

    available: bool
    reason: AgentsReason | None
    basis: str
    window_start: datetime
    window_end: datetime
    rows: list[AgentUsageRow]
    truncated: bool


class ChargebackResponse(CostCenterReport):
    domain_id: str
    generated_at: datetime
    agents: AgentsTable
