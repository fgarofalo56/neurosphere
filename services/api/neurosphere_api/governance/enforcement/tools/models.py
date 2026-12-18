"""Response bodies of the tool-call guard routes (PRP-113 item 5).

Read-only: bindings change mode only through PRP-108's ``enforcement_mode_change`` action. No
body carries a tool argument; the summary names a tool only by its registry name (or
``server/tool`` for an external MCP tool).
"""

from typing import Any, Literal

from pydantic import BaseModel, Field

from neurosphere_api.governance.policy.models import PointCapabilityView

__all__ = [
    "CAPABILITY_STATEMENT",
    "ToolBindingList",
    "ToolBindingView",
    "ToolDecisionCount",
    "ToolDecisionSummary",
]

CAPABILITY_STATEMENT = "blocks NeuroSphere's own tool calls only"

GuardPointName = Literal["tool_call", "mcp_server", "mcp_client"]
EffectName = Literal["allow", "audit", "deny"]
GuardState = Literal["active", "disabled"]


class EffectCounts(BaseModel):
    allow: int = 0
    audit: int = 0
    deny: int = 0


class ToolBindingView(BaseModel):
    """One ``tool_call``, ``mcp_server`` or ``mcp_client`` binding in the domain, with the
    guard's decisions at its point in the domain over the last 24 hours."""

    binding: dict[str, Any]
    etag: str
    version: int
    retired: bool
    capability: PointCapabilityView | None = None
    statement: str = CAPABILITY_STATEMENT
    last_24h: EffectCounts = Field(default_factory=EffectCounts)


class ToolBindingList(BaseModel):
    guard_state: GuardState
    statement: str = CAPABILITY_STATEMENT
    items: list[ToolBindingView]


class ToolDecisionCount(BaseModel):
    point: GuardPointName
    tool: str
    effect: EffectName
    count: int


class ToolDecisionSummary(BaseModel):
    """Counts by effect, point and tool over the window, in one domain.

    ``source`` is ``process``: the counts are this API instance's in-process guard counters
    (bounded, reset at restart); the durable record of each deny and would-deny is the
    ``govpolicy.decide`` audit chain.
    """

    domain_id: str
    since: str
    until: str
    window_hours: int = 24
    guard_state: GuardState
    source: Literal["process"] = "process"
    items: list[ToolDecisionCount]
