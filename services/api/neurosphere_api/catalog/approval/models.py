"""Approval routes accept intent metadata, never identity or prerequisite checks."""

from typing import Annotated, Any, Literal

from neurosphere_contracts.actions.v1.action_intent import PrerequisiteResult
from pydantic import BaseModel, ConfigDict, Field

from neurosphere_api.actions.models import ActionView


class SubmitBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    idempotency_key: Annotated[str, Field(pattern=r"^[A-Za-z0-9._:-]{16,128}$")]
    channel: Literal["button", "chat", "rest", "mcp"] = "rest"


class SuspendBody(SubmitBody):
    reason_code: Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")]
    evidence: list[str] = Field(default_factory=list[str], max_length=10)


class ApprovalStatus(BaseModel):
    entity_id: str
    approval: dict[str, Any]
    open_intent: ActionView | None
    mode: str
    prerequisite_results: list[PrerequisiteResult]
    effect: Literal["neurosphere_state"] = "neurosphere_state"


class PendingApprovals(BaseModel):
    items: list[ActionView]
    next_cursor: str | None
