"""``app.state.tool_guard``: the three tool-call guards the builder installs (PRP-113).

Kept free of governance-engine imports so the copilot engine and the MCP server and client can
read it: they see only the copilot registry's :class:`ToolDecisionHook` and the
:class:`McpCallGuard` protocol. ``runtime/builders/tool_guard.py`` builds the real guards
(``neurosphere_core.governance.enforcement.tools``) and publishes them here.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final, Protocol, runtime_checkable

from neurosphere_core.scope import IdentityScope

if TYPE_CHECKING:  # typing only: the MCP client must not load the copilot package (PRP-22)
    from neurosphere_core.copilot.tools.registry import ToolDecision, ToolDecisionHook

__all__ = [
    "STATE_ATTRIBUTE",
    "McpCallGuard",
    "ToolGuards",
    "tool_guards",
]

STATE_ATTRIBUTE: Final = "tool_guard"


@runtime_checkable
class McpCallGuard(Protocol):
    """Decides an outbound call to a registered external MCP server's tool (point mcp_client)."""

    async def check(self, scope: IdentityScope, server_id: str, tool_name: str) -> ToolDecision: ...


@dataclass(frozen=True, slots=True)
class ToolGuards:
    """The guards per point. ``counters`` is the shared in-process counter object (read by the
    summary route); ``None`` on a point means that point is not guarded."""

    copilot: ToolDecisionHook | None
    mcp_server: ToolDecisionHook | None
    mcp_client: McpCallGuard | None
    counters: Any = None


def tool_guards(state: object) -> ToolGuards | None:
    """``app.state.tool_guard`` when the builder installed it, else ``None`` (no guard)."""
    guards = getattr(state, STATE_ATTRIBUTE, None)
    return guards if isinstance(guards, ToolGuards) else None
