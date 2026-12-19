"""Payload models for exactly the verified fields (docs/connectors/verification/github-copilot.md).

Person-level and content-like fields (``login``, ``name``, ``email``, teams, editors, per-user
report fields, per-language and per-model breakdowns) are never modelled: pydantic drops every
undeclared key at parse time, so none can reach an output, a log or a status document.
"""

from __future__ import annotations

from typing import Annotated, Any, Final

from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr

__all__ = ["PLAN_TYPES", "DayRecord", "Seat", "SeatPage"]

PLAN_TYPES: Final = frozenset({"business", "enterprise", "unknown", "access"})
_BASE = ConfigDict(extra="ignore", frozen=True, populate_by_name=True)
_Count = Annotated[StrictInt, Field(ge=0)]


class Assignee(BaseModel):
    """Only the opaque numeric id of the documented Simple User object."""

    model_config = _BASE
    id: StrictInt


class Seat(BaseModel):
    model_config = _BASE
    assignee: Assignee
    plan_type: Annotated[StrictStr | None, Field(max_length=32)] = None
    pending_cancellation_date: Annotated[StrictStr | None, Field(max_length=32)] = None
    last_activity_at: Annotated[StrictStr | None, Field(max_length=64)] = None

    @property
    def plan(self) -> str:
        plan = (self.plan_type or "").strip().lower()
        return plan if plan in PLAN_TYPES else "unknown"


class SeatPage(BaseModel):
    model_config = _BASE
    total_seats: _Count | None = None
    seats: list[dict[str, Any]] = Field(default_factory=list)


class DayRecord(BaseModel):
    """One daily aggregate record. A missing count stays None (unknown), never 0."""

    model_config = _BASE
    day: Annotated[StrictStr, Field(max_length=10)]
    daily_active_users: _Count | None = None
    weekly_active_users: _Count | None = None
    monthly_active_users: _Count | None = None
    user_initiated_interaction_count: _Count | None = None
    code_generation_activity_count: _Count | None = None
    code_acceptance_activity_count: _Count | None = None
