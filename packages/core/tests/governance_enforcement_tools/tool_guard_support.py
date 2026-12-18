"""Shared fixtures of the PRP-113 tool-guard core tests (synthetic data only, no I/O).

Policies are published through PRP-105's real engine harness (``governance_policy``), so the
guard reads exactly what the engine writes: bindings start at ``audit`` and reach ``enforce``
only through ``BindingStore.set_mode`` (what PRP-108's ``enforcement_mode_change`` calls).
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import governance_policy.decide_helpers as _decide  # pyright: ignore[reportMissingImports]
import governance_policy.rules.rules_helpers as _rules  # pyright: ignore[reportMissingImports]
from neurosphere_contracts.catalog.v1.tool import Tool
from neurosphere_core.copilot.tools.args import ToolArgs
from neurosphere_core.copilot.tools.models import ToolResult
from neurosphere_core.copilot.tools.registry import (
    RefusalEvent,
    ToolCallEvent,
    ToolSpec,
)
from neurosphere_core.governance.enforcement.tools import (
    CachedEntityReads,
    GuardPoint,
    PolicyToolGuard,
    ToolGuardCounters,
    ToolGuardRecord,
    builtin_tool_subject,
    external_tool_subject,
)
from neurosphere_core.governance.policy import PolicyDecider
from neurosphere_core.scope import IdentityScope

# Typed re-exports of PRP-105's decide harness (an untyped sibling test package to pyright).
Engine = Any
Spy = Any
DOMAIN_A: str = _decide.DOMAIN_A
PII_SOURCE: str = _decide.PII_SOURCE
CONTROL: str = _decide.CONTROL
SCOPE_A: IdentityScope = _decide.SCOPE_A
CATALOG_SCOPE: IdentityScope = _rules.SCOPE
WORKER_ID: str = _decide.WORKER_ID


def at(seconds: float) -> datetime:
    return _decide.at(seconds)


def scope_for(allowed: Sequence[str], *, hex_char: str = "e") -> IdentityScope:
    return _decide.scope_for(allowed, hex_char=hex_char)


async def publish(engine: Any, kind: str, *, domain: str = DOMAIN_A) -> str:
    return await _decide.publish(engine, kind, domain=domain)


async def set_mode(engine: Any, policy_id: str, point: str, mode: str) -> None:
    await _decide.set_mode(engine, policy_id, point, mode)


async def approve_exception(engine: Any, *, policy_id: str, rule_id: str, subject: str) -> str:
    return await _decide.approve_exception(
        engine, policy_id=policy_id, rule_id=rule_id, subject=subject
    )


def reads(name: str, src: str, dst: str) -> Any:
    return _rules.reads(name, src, dst)


__all__ = [
    "CATALOG_SCOPE",
    "CONTROL",
    "DOMAIN_A",
    "PII_SOURCE",
    "SCOPE_A",
    "TOOL",
    "TOOL_ID",
    "Clock",
    "GuardWorld",
    "HandlerSpy",
    "Observer",
    "Recorder",
    "SecretArgs",
    "Sink",
    "Spy",
    "approve_exception",
    "at",
    "guard_world",
    "publish",
    "scope_for",
    "set_mode",
    "spec",
]

_TOOL_EXAMPLE = (
    Path(__file__).resolve().parents[3]
    / "contracts"
    / "schemas"
    / "catalog"
    / "v1"
    / "examples"
    / "valid"
    / "tool.minimal-and-typical.json"
)
TOOL = "search_catalog"
TOOL_ID = builtin_tool_subject("commercial", "acme", TOOL).tool_id or ""
SERVER = "mcp-" + "a" * 32
EXTERNAL = external_tool_subject("commercial", "acme", SERVER, "lookup")


class SecretArgs(ToolArgs):
    """One free-text argument whose value must never leave the registry."""

    text: str = ""


@dataclass
class HandlerSpy:
    calls: int = 0

    async def __call__(self, scope: IdentityScope, args: Any) -> ToolResult:
        self.calls += 1
        return ToolResult(tool=TOOL, records=(), citations=(), domain_ids=(DOMAIN_A,))


def spec(handler: HandlerSpy, name: str = TOOL) -> ToolSpec:
    from neurosphere_core.auth.scope import Permission

    return ToolSpec(name, "test tool", SecretArgs, Permission.DATA_READ, handler)


@dataclass
class Observer:
    events: list[ToolCallEvent] = field(default_factory=list[ToolCallEvent])

    async def tool_called(self, event: ToolCallEvent) -> None:
        self.events.append(event)


@dataclass
class Sink:
    events: list[RefusalEvent] = field(default_factory=list[RefusalEvent])

    def refused(self, event: RefusalEvent) -> None:
        self.events.append(event)


@dataclass
class Recorder:
    records: list[ToolGuardRecord] = field(default_factory=list[ToolGuardRecord])

    async def record(self, scope: IdentityScope, record: ToolGuardRecord) -> None:
        self.records.append(record)


class Clock:
    """A settable clock (seconds after the harness ``NOW``)."""

    def __init__(self, seconds: float = 1.0) -> None:
        self.seconds = seconds

    def __call__(self) -> datetime:
        return at(self.seconds)


@dataclass
class GuardWorld:
    engine: Engine
    policies: Spy
    bindings: Spy
    exceptions: Spy
    catalog: Spy
    settings: Any
    clock: Clock
    recorder: Recorder
    counters: ToolGuardCounters
    decider: PolicyDecider

    def guard(self, point: GuardPoint = "tool_call") -> PolicyToolGuard:
        return PolicyToolGuard(
            self.decider,
            self.bindings,  # type: ignore[arg-type]
            point=point,
            catalog=self.catalog,  # type: ignore[arg-type]
            recorder=self.recorder,
            counters=self.counters,
            clock=self.clock,
        )

    def store_calls(self) -> list[str]:
        return [*self.policies.calls, *self.bindings.calls, *self.exceptions.calls]

    def reset_calls(self) -> None:
        for spy in (self.policies, self.bindings, self.exceptions, self.catalog):
            spy.calls.clear()


def tool_entity(tool_id: str, domain: str = DOMAIN_A) -> Tool:
    """A catalog ``Tool`` registered under ``tool_id`` (clarification 4: its canonical id)."""
    raw = json.loads(_TOOL_EXAMPLE.read_text(encoding="utf-8"))
    raw.update(
        id=tool_id,
        customer_id="acme",
        domain_id=domain,
        version=1,
        etag="caller-etag",
        display_name="Tool " + tool_id.rsplit(":", 1)[-1],
        source_id="builtin",
        mcp_server_ref=None,
        tool_kind="function",
    )
    return Tool.model_validate(raw)


async def register_tool(engine: Engine, tool_id: str, *, reads_pii: bool = True) -> None:
    """Register ``tool_id`` in the catalog, with a ``reads`` edge to the PII source."""
    await engine.catalog.create_entity(CATALOG_SCOPE, tool_entity(tool_id))
    if reads_pii:
        name = "r-" + tool_id.rsplit(":", 1)[-1].replace("/", "-").replace("_", "-")
        await engine.catalog.put_edge(CATALOG_SCOPE, reads(name, tool_id, PII_SOURCE), None)


async def guard_world(
    *, tool_reads_pii: bool = True, extra_tools: Sequence[str] = ()
) -> GuardWorld:
    """PRP-105's world plus the built-in tool and the external tool registered in the catalog,
    each with a ``reads`` edge to the PII source."""
    engine = await _decide.world()
    for tool_id in (TOOL_ID, EXTERNAL.tool_id or "", *extra_tools):
        await register_tool(engine, tool_id, reads_pii=tool_reads_pii)
    settings = _decide.Settings()
    clock = Clock()
    policies, bindings, exceptions = (
        _decide.Spy(engine.policies),
        _decide.Spy(engine.bindings),
        _decide.Spy(engine.exceptions),
    )
    catalog = _decide.Spy(engine.catalog)
    cached = CachedEntityReads(
        catalog,  # type: ignore[arg-type]
        ttl=lambda: settings.ttl,
        clock=clock,
    )
    decider = PolicyDecider(
        policies,  # type: ignore[arg-type]
        bindings,  # type: ignore[arg-type]
        exceptions,  # type: ignore[arg-type]
        catalog=cached.as_repository(),
        settings=settings,
    )
    return GuardWorld(
        engine=engine,
        policies=policies,
        bindings=bindings,
        exceptions=exceptions,
        catalog=catalog,
        settings=settings,
        clock=clock,
        recorder=Recorder(),
        counters=ToolGuardCounters(),
        decider=decider,
    )
