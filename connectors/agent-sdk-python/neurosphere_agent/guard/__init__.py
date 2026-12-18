"""Cooperative policy guard (PRP-114): ask NeuroSphere before a model call, tool use or data
access, and get ``allow``, ``deny`` or ``audit`` back with the matching rule ids.

The guard is cooperative, not a security boundary; enforcement happens only at the gateway
(PRP-112) and on NeuroSphere's own tool paths (PRP-113).

An agent that does not ask is not constrained by the guard, and the answer is advice the agent's
own code chooses to follow::

    from neurosphere_agent import guard

    decision = guard.check_model("gpt-4o")
    if decision.effect == "deny":
        ...  # pick another model, or stop and tell the user
    guard.require_allowed(guard.check_tool(tool_id))  # raises GuardDenied on deny

The guard asks ``POST /api/v1/governance/decide`` with the producer credential ``ns.init`` uses
(``NS_AGENT_INGEST_URL``, ``NS_AGENT_INGEST_TOKEN``) about the agent ``NS_AGENT_ID`` names. It
caches each answer for the server's ``cache_ttl_seconds``. When it cannot ask it answers from its
failure mode (``fail_open`` by default: ``allow`` with ``fail_open=True``; ``fail_closed``:
``deny`` with reason ``guard_unavailable``), logs one warning per outage, and reports how many
answers failed open on its next successful call. Apart from ``require_allowed`` it never raises.
"""

from __future__ import annotations

from neurosphere_agent.guard._core import (
    Guard,
    Reason,
    check_data_access,
    check_model,
    check_tool,
    configure_guard,
    guard_stats,
    reset_guard,
)
from neurosphere_agent.guard.options import (
    ENV_FAILURE_MODE,
    GuardDecision,
    GuardDenied,
    GuardMatch,
    GuardOptions,
    require_allowed,
)

__all__ = [
    "ENV_FAILURE_MODE",
    "Guard",
    "GuardDecision",
    "GuardDenied",
    "GuardMatch",
    "GuardOptions",
    "Reason",
    "check_data_access",
    "check_model",
    "check_tool",
    "configure_guard",
    "guard_stats",
    "require_allowed",
    "reset_guard",
]
