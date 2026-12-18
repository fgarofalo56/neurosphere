"""Tool-call guard builder (PRP-113): installs ``app.state.tool_guard``.

Component ``tool_guard`` is OPTIONAL and runs after ``planes``, ``copilot``, ``mcp`` and
``governance``. Rules, in order:

1. ``NS_TOOL_GUARD_*`` invalid -> ``failed`` ``tool_guard_settings_invalid``.
2. ``NS_TOOL_GUARD_ENABLED=false`` -> ``disabled``; no hook is attached anywhere and a WARNING
   says so at startup (the emergency switch of the runbook): calls behave as before PRP-113.
3. No governance policy plane: ``disabled`` when governance is off by setting
   (``NS_GOVPOLICY_ENABLED=false``); any other cause logs a WARNING (stored ``enforce``
   bindings are then not enforced) and reports ``failed`` (reason
   ``governance_policy_unavailable``) when governance broke (invalid settings or seed),
   ``disabled`` when it merely has no backend. Calls behave as before PRP-113.
4. Otherwise three :class:`~neurosphere_core.governance.enforcement.tools.PolicyToolGuard`
   instances share ONE :class:`PolicyDecider` over the plane's stores (no audit recorder of its
   own: the guard writes ``govpolicy.decide`` with the point and tool name), the catalog
   through :class:`CachedEntityReads`, one counter set and one audit recorder:

   * ``tool_call``: re-publishes ``app.state.copilot_extra_ports`` as
     :class:`~neurosphere_api.copilot.engine.GuardedExtraPorts` (same ports plus the guard), so
     every copilot turn's registry asks it;
   * ``mcp_server``: read by the MCP server factory each time it builds a per-request registry;
   * ``mcp_client``: attached to the shared ``ExternalMcpClient`` (``attach_guard``).

   ``app.state.tool_guard`` is the :class:`ToolGuards` and the component is ``ok``.

Setting: ``NS_TOOL_GUARD_ENABLED`` (default true).
"""

from __future__ import annotations

import logging
from dataclasses import fields
from typing import Final

from neurosphere_core.catalog import CatalogRepository
from neurosphere_core.governance.enforcement.tools import (
    AuditToolGuardRecorder,
    CachedEntityReads,
    GuardPoint,
    McpClientGuard,
    PolicyToolGuard,
    ToolGuardCounters,
)
from neurosphere_core.governance.policy import PolicyDecider
from pydantic import ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

from neurosphere_api.copilot.engine import GuardedExtraPorts
from neurosphere_api.copilot.tooling import CopilotExtraPorts
from neurosphere_api.governance.enforcement.tools.state import STATE_ATTRIBUTE, ToolGuards
from neurosphere_api.governance.policy.deps import OFF_REASON_ATTRIBUTE as GOVPOLICY_OFF_REASON
from neurosphere_api.governance.policy.deps import STATE_ATTRIBUTE as GOVPOLICY_STATE
from neurosphere_api.governance.policy.deps import GovernancePolicyPlane
from neurosphere_api.mcp.admin.router import STATE_ATTRIBUTE as MCP_ADMIN_STATE
from neurosphere_api.mcp.admin.service import McpAdminPlane
from neurosphere_api.runtime.builders import CATALOG_REPOSITORY, BuildContext, BuilderSpec
from neurosphere_api.runtime.builders.governance import SEED_INVALID as GOVPOLICY_SEED_INVALID
from neurosphere_api.runtime.builders.governance import (
    SETTINGS_INVALID as GOVPOLICY_SETTINGS_INVALID,
)

__all__ = ["BUILDER", "COMPONENTS", "ToolGuardSettings", "build"]

COMPONENTS: Final = ("tool_guard",)
_COMPONENT: Final = "tool_guard"
SETTINGS_INVALID: Final = "tool_guard_settings_invalid"
GOVERNANCE_UNAVAILABLE: Final = "governance_policy_unavailable"
_GOVERNANCE_BROKEN: Final = frozenset({GOVPOLICY_SETTINGS_INVALID, GOVPOLICY_SEED_INVALID})

_log = logging.getLogger("neurosphere_api.runtime")


class ToolGuardSettings(BaseSettings):
    """``NS_TOOL_GUARD_*``."""

    model_config = SettingsConfigDict(
        env_prefix="NS_TOOL_GUARD_", frozen=True, extra="ignore", hide_input_in_errors=True
    )

    enabled: bool = True


def _mcp_admin(ctx: BuildContext) -> McpAdminPlane | None:
    plane = getattr(ctx.app.state, MCP_ADMIN_STATE, None)
    return plane if isinstance(plane, McpAdminPlane) else None


def _detach(ctx: BuildContext) -> None:
    setattr(ctx.app.state, STATE_ATTRIBUTE, None)
    admin = _mcp_admin(ctx)
    if admin is not None:
        admin.client.attach_guard(None)


def _attach_copilot(ctx: BuildContext, guard: PolicyToolGuard) -> None:
    """Re-publish the copilot's extra ports with the guard (same ports, nothing else changes)."""
    state = ctx.app.state
    if getattr(state, "copilot_model_adapter", None) is None:
        return  # the copilot is not configured: nothing to guard
    extra = getattr(state, "copilot_extra_ports", None)
    ports = extra if isinstance(extra, CopilotExtraPorts) else CopilotExtraPorts()
    values = {f.name: getattr(ports, f.name) for f in fields(CopilotExtraPorts)}
    state.copilot_extra_ports = GuardedExtraPorts(**values, decision_hook=guard)


def build(ctx: BuildContext) -> None:
    _detach(ctx)
    try:
        settings = ToolGuardSettings()
    except ValidationError:
        ctx.failed(_COMPONENT, SETTINGS_INVALID)
        return
    if not settings.enabled:
        _log.warning(
            "component %s disabled by NS_TOOL_GUARD_ENABLED=false: copilot, MCP server and MCP "
            "client tool calls run without the governance policy decision",
            _COMPONENT,
        )
        ctx.disabled(_COMPONENT)
        return
    plane = getattr(ctx.app.state, GOVPOLICY_STATE, None)
    if not isinstance(plane, GovernancePolicyPlane):
        off_reason = getattr(ctx.app.state, GOVPOLICY_OFF_REASON, None)
        if off_reason == "setting_off":  # an operator choice: governance is off, so is the guard
            _log.info("component %s disabled: governance policy is off", _COMPONENT)
            ctx.disabled(_COMPONENT)
            return
        # Any other cause leaves stored `enforce` bindings unenforced: say so loudly.
        _log.warning(
            "component %s unavailable: %s (governance policy off reason: %s); stored enforce "
            "bindings are NOT enforced on copilot, MCP server and MCP client tool calls",
            _COMPONENT,
            GOVERNANCE_UNAVAILABLE,
            off_reason,
        )
        if off_reason in _GOVERNANCE_BROKEN:
            # Governance was switched on and broke: report failed (not disabled) so status and
            # readiness show it. A mere missing backend (no store, so no bindings) stays disabled,
            # as the governance component itself does.
            ctx.failed(_COMPONENT, GOVERNANCE_UNAVAILABLE)
        else:
            ctx.disabled(_COMPONENT)
        return
    shared = ctx.maybe_shared(CATALOG_REPOSITORY)
    catalog = shared if isinstance(shared, CatalogRepository) else None
    cached: CatalogRepository | None = None
    holder: list[PolicyDecider] = []

    def ttl() -> int:
        return holder[0].ttl_seconds() if holder else 0

    if catalog is not None:
        cached = CachedEntityReads(catalog, ttl=ttl, clock=plane.clock).as_repository()
    decider = PolicyDecider(plane.policies, plane.bindings, plane.exceptions, catalog=cached)
    holder.append(decider)
    counters = ToolGuardCounters()
    recorder = AuditToolGuardRecorder(plane.audit)

    def guard(point: GuardPoint) -> PolicyToolGuard:
        return PolicyToolGuard(
            decider,
            plane.bindings,
            point=point,
            catalog=catalog,
            recorder=recorder,
            counters=counters,
            clock=plane.clock,
        )

    copilot = guard("tool_call")
    server = guard("mcp_server")
    client = McpClientGuard(guard("mcp_client"))
    setattr(
        ctx.app.state,
        STATE_ATTRIBUTE,
        ToolGuards(copilot=copilot, mcp_server=server, mcp_client=client, counters=counters),
    )
    _attach_copilot(ctx, copilot)
    admin = _mcp_admin(ctx)
    if admin is not None:
        admin.client.attach_guard(client)
    ctx.ok(_COMPONENT)


BUILDER: Final = BuilderSpec("tool_guard", COMPONENTS, build)
