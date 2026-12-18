"""The MCP client's tool-call guard adapter (PRP-113, point ``mcp_client``).

:func:`enforce_call_guard` asks the attached :class:`McpCallGuard` about one outbound call and
turns a ``deny`` into ``ForbiddenError`` (reason ``policy_denied`` or ``policy_unavailable``; the
same code, reason and detail as the copilot's ``ToolPolicyDeniedError``). A guard that raises,
or answers anything but a decision, is a ``deny`` with ``policy_unavailable``: the call is inside
NeuroSphere's own boundary, so it fails closed. It runs before ``check_callable`` and before any
connection is opened, so a denied call never reaches the network.

The client package never imports the copilot or the action plane (PRP-22 isolation, pinned by
``mcp_api/test_client.py``): the decision is read by attribute, not by type.
"""

from __future__ import annotations

import logging
from typing import Final

from neurosphere_core.errors import ForbiddenError
from neurosphere_core.scope import IdentityScope

from neurosphere_api.governance.enforcement.tools.state import McpCallGuard

__all__ = ["McpCallGuard", "enforce_call_guard"]

_LOG = logging.getLogger("neurosphere_api.mcp.client")
_MAX_IDS: Final = 10
_EFFECTS: Final = frozenset({"allow", "audit", "deny"})


def _ids(value: object) -> tuple[str, ...]:
    if not isinstance(value, tuple):
        return ()
    return tuple(v for v in value if isinstance(v, str))[:_MAX_IDS]  # pyright: ignore[reportUnknownVariableType]


def _denied(reason: str, policy_ids: tuple[str, ...], rule_ids: tuple[str, ...]) -> ForbiddenError:
    if reason == "policy_unavailable":
        return ForbiddenError("the governance policy decision is unavailable", reason=reason)
    detail = "denied by governance policy"
    if policy_ids:
        detail += "; policies: " + ",".join(policy_ids)
    if rule_ids:
        detail += "; rules: " + ",".join(rule_ids)
    return ForbiddenError(detail, reason="policy_denied")


async def enforce_call_guard(
    guard: McpCallGuard, scope: IdentityScope, server_id: str, tool_name: str
) -> str:
    """The guard's effect (``allow`` or ``audit``); raises ``ForbiddenError`` on ``deny``."""
    try:
        decision = await guard.check(scope, server_id, tool_name)
        effect = getattr(decision, "effect", None)
    except Exception as exc:
        _LOG.warning("mcp client guard failed", extra={"reason": type(exc).__name__})
        raise _denied("policy_unavailable", (), ()) from None
    if effect not in _EFFECTS:
        raise _denied("policy_unavailable", (), ())
    if effect == "deny":
        unavailable = getattr(decision, "reason", None) == "policy_unavailable"
        raise _denied(
            "policy_unavailable" if unavailable else "policy_denied",
            _ids(getattr(decision, "policy_ids", ())),
            _ids(getattr(decision, "rule_ids", ())),
        )
    return str(effect)
