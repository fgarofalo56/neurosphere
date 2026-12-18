"""Shared composition of the PRP-113 API tests: PRP-105's ``compose_governance`` with the
``tool_guard`` builder run right after the governance builder (as in ``default_builders``).

A stub copilot model adapter is set (so the builder re-publishes the copilot's extra ports) and,
when given, an MCP admin plane over a client harness (so the builder attaches the client guard).
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import govpolicy_api_harness as gh  # pyright: ignore[reportMissingImports]
import pytest
from copilot_api_harness import ScriptedAdapter, say  # pyright: ignore[reportMissingImports]
from neurosphere_api.mcp.admin import McpAdminPlane, configure_mcp_admin
from neurosphere_api.runtime.builders import BuildContext, BuilderSpec
from neurosphere_api.runtime.builders import governance as governance_builder
from neurosphere_api.runtime.builders import tool_guard as builder
from neurosphere_core.audit import AuditRepository, InMemoryAuditStore

__all__ = ["compose_tool_guard", "patch_governance_builder"]


def patch_governance_builder(
    monkeypatch: pytest.MonkeyPatch, *, copilot: bool = True, mcp: Any = None
) -> None:
    """Make ``govpolicy_api_harness`` compose governance + tool_guard (for ``GovWorld`` too)."""

    def build(ctx: BuildContext) -> None:
        governance_builder.BUILDER.build(ctx)
        if copilot:
            ctx.app.state.copilot_model_adapter = ScriptedAdapter(say("hi"))
        if mcp is not None:
            audit = AuditRepository(InMemoryAuditStore())
            configure_mcp_admin(
                ctx.app, McpAdminPlane(registry=mcp.registry, client=mcp.client, audit=audit)
            )
        builder.build(ctx)

    combined = BuilderSpec(
        "governance+tool_guard", governance_builder.COMPONENTS + builder.COMPONENTS, build
    )
    monkeypatch.setattr(gh, "governance_builder", SimpleNamespace(BUILDER=combined))


def compose_tool_guard(
    monkeypatch: pytest.MonkeyPatch, *, copilot: bool = True, mcp: Any = None, **env: str
) -> Any:
    patch_governance_builder(monkeypatch, copilot=copilot, mcp=mcp)
    return gh.compose_governance(monkeypatch, **env)
