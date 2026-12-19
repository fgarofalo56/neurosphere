"""PRP-116 item 4 (core): copilot registration, the decision hook and the tool-call observer."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from neurosphere_core.copilot.tools import (
    COPILOT_TOOL_NAMES,
    GOVERNANCE_TOOL_NAMES,
    TOOL_NAMES,
    ToolDependencies,
    build_default_registry,
)
from neurosphere_core.copilot.tools.errors import ToolPolicyDeniedError
from neurosphere_core.copilot.tools.registry import ToolCallEvent, ToolDecision
from neurosphere_core.scope import IdentityScope

from .gov_tools_world import ANALYST, D1, STEWARD, VIEWER, World, build_world


@pytest.fixture
async def world() -> World:
    return await build_world()


class Hook:
    def __init__(self, deny: set[str] | None = None) -> None:
        self.asked: list[str] = []
        self.deny = deny or set()

    async def before_invoke(self, spec_name: str, scope: IdentityScope) -> ToolDecision:
        self.asked.append(spec_name)
        if spec_name in self.deny:
            return ToolDecision(effect="deny", reason="policy_denied", rule_ids=("r1",))
        return ToolDecision(effect="allow")


class Observer:
    def __init__(self) -> None:
        self.events: list[ToolCallEvent] = []

    async def tool_called(self, event: ToolCallEvent) -> None:
        self.events.append(event)


def test_default_registry_still_has_exactly_five_tools() -> None:
    anything: Any = SimpleNamespace()
    reg = build_default_registry(
        ToolDependencies(
            catalog=anything,
            metrics=anything,
            recommendations=anything,
            evidence=anything,
            drafter=anything,
        )
    )
    assert reg.names == tuple(sorted(TOOL_NAMES)) and len(reg.names) == 5
    assert not set(GOVERNANCE_TOOL_NAMES) & set(reg.names)


def test_copilot_registry_adds_the_seven_when_bound(world: World) -> None:
    reg = world.copilot_registry()
    assert set(GOVERNANCE_TOOL_NAMES) <= set(reg.names)
    assert len(GOVERNANCE_TOOL_NAMES) == 7
    assert not set(GOVERNANCE_TOOL_NAMES) & set(COPILOT_TOOL_NAMES)


@pytest.mark.parametrize("source", ["off", "raises"])
def test_copilot_registry_omits_them_when_the_component_is_off(world: World, source: str) -> None:
    def off() -> None:
        return None

    def raises() -> None:
        raise RuntimeError("store down")

    reg = world.copilot_registry(off if source == "off" else raises)
    assert not set(GOVERNANCE_TOOL_NAMES) & set(reg.names)
    assert set(TOOL_NAMES) <= set(reg.names)


def test_explorer_off_removes_only_search_interactions(world: World) -> None:
    reg = world.copilot_registry(lambda: world.ports(interactions=None))
    assert "search_interactions" not in reg.names
    assert "list_violations" in reg.names


async def test_decision_hook_runs_before_each_governance_tool(world: World) -> None:
    hook = Hook(deny={"list_violations", "draft_enforcement_mode_change"})
    reg = world.copilot_registry().with_decision_hook(hook, point="tool_call")
    await reg.invoke("list_policies", {}, VIEWER)
    with pytest.raises(ToolPolicyDeniedError):
        await reg.invoke("list_violations", {}, VIEWER)
    with pytest.raises(ToolPolicyDeniedError):
        await reg.invoke(
            "draft_enforcement_mode_change",
            {"binding_id": world.binding_ids["tool_call"], "mode": "off"},
            STEWARD,
        )
    assert hook.asked == ["list_policies", "list_violations", "draft_enforcement_mode_change"]
    assert world.drafter.requests == []  # the denied draft never reached the drafter


async def test_observer_sees_names_counts_and_domains_never_arguments(world: World) -> None:
    observer = Observer()
    reg = world.copilot_registry(observer=observer)
    await reg.invoke("explain_violation", {"violation_id": world.pii_violation}, VIEWER)
    with pytest.raises(Exception):  # noqa: B017 - any refusal
        await reg.invoke("search_interactions", {"domain_id": D1}, ANALYST)
    allowed, refused = observer.events
    assert (allowed.tool, allowed.outcome) == ("explain_violation", "allowed")
    assert allowed.record_count == 1
    assert allowed.domain_ids == (D1,)
    assert (refused.outcome, refused.reason) == ("refused", "scope_argument_refused")
    for event in observer.events:
        assert world.pii_violation not in repr(event)
