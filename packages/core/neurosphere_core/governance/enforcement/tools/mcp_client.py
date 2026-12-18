"""The ``mcp_client`` point: the guard in front of an outbound call to an external MCP server.

:class:`McpClientGuard` decides one call to a registered external server's tool through a
:class:`~.guard.PolicyToolGuard` at point ``mcp_client``. The subjects are the derived server id
and the server-scoped tool id (:func:`~.subject.external_tool_subject`), so a binding may target
one server or one of its tools. The connector calls :meth:`check` BEFORE ``check_callable`` and
before any connection is opened; a ``deny`` ends the call there.
"""

from __future__ import annotations

from neurosphere_core.copilot.tools.registry import ToolDecision
from neurosphere_core.governance.enforcement.tools.guard import PolicyToolGuard
from neurosphere_core.governance.enforcement.tools.subject import external_tool_subject
from neurosphere_core.scope import IdentityScope

__all__ = ["McpClientGuard"]


class McpClientGuard:
    """Decides outbound external MCP tool calls (see the module docstring)."""

    def __init__(self, guard: PolicyToolGuard) -> None:
        if guard.point != "mcp_client":
            raise ValueError("the MCP client guard decides point mcp_client only")
        self._guard = guard

    @property
    def guard(self) -> PolicyToolGuard:
        return self._guard

    async def check(self, scope: IdentityScope, server_id: str, tool_name: str) -> ToolDecision:
        """The decision for calling ``tool_name`` on ``server_id``; never raises."""
        subject = external_tool_subject(scope.cloud, scope.customer_id, server_id, tool_name)
        return await self._guard.decide_subject(scope, subject)
