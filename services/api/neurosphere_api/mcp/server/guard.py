"""The MCP server's tool-call guard adapter (PRP-113, point ``mcp_server``).

:func:`server_decision_hook` returns the guard the ``tool_guard`` builder published on
``app.state.tool_guard`` for the NeuroSphere MCP server's tools, or ``None`` when the component
is disabled. The factory reads it every time it builds a per-request registry, so a guard
attached after the MCP server was built is still used, and ``tools/call`` and
``resources/read`` (which reads recommendations through the same registry) both go through it.
"""

from __future__ import annotations

from neurosphere_core.copilot.tools.registry import ToolDecisionHook

from neurosphere_api.governance.enforcement.tools.state import tool_guards

__all__ = ["server_decision_hook"]


def server_decision_hook(app_state: object) -> ToolDecisionHook | None:
    """The ``mcp_server`` guard on ``app_state``, else ``None`` (unguarded)."""
    guards = tool_guards(app_state)
    return guards.mcp_server if guards is not None else None
