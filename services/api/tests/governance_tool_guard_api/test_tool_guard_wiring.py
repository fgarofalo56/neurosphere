"""PRP-113 item 3: the guard on the copilot and MCP server paths, and the ``tool_guard`` builder.

* the builder installs ``app.state.tool_guard`` over the governance plane, re-publishes the
  copilot's extra ports with the guard, and is ``disabled`` when governance is off or
  ``NS_TOOL_GUARD_ENABLED=false`` (no hook anywhere: calls behave as before);
* a copilot turn through the real HTTP stack asks the hook for every tool call; a deny ends the
  turn ``denied`` with ``policy_denied`` and the tool handler never runs;
* an MCP ``tools/call`` and the ``recommendations/recent`` resource read ask the hook through
  the per-request registry; a deny is a ``forbidden`` tool error and the handler never runs.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import client_fixtures as cf  # pyright: ignore[reportMissingImports]
import conftest_server as cs  # pyright: ignore[reportMissingImports]
import govpolicy_api_harness as gh  # pyright: ignore[reportMissingImports]
import pytest
from action_plane_harness import ALICE, FINANCE  # pyright: ignore[reportMissingImports]
from copilot_api_harness import (  # pyright: ignore[reportMissingImports]
    ScriptedAdapter,
    call,
    query_args,
    say,
)
from copilot_http_harness import make_http  # pyright: ignore[reportMissingImports]
from neurosphere_api.copilot.engine import GuardedExtraPorts
from neurosphere_api.copilot.models import DeniedEvent
from neurosphere_api.governance.enforcement.tools.state import ToolGuards, tool_guards
from neurosphere_core.copilot.tools.registry import ToolDecision
from neurosphere_core.governance.enforcement.tools import McpClientGuard, PolicyToolGuard
from neurosphere_core.scope import IdentityScope
from tool_guard_api_harness import compose_tool_guard  # pyright: ignore[reportMissingImports]


@dataclass
class Hook:
    """A decision hook answering ``effect`` and recording what it was asked."""

    effect: str = "deny"
    seen: list[tuple[str, str]] = field(default_factory=list[tuple[str, str]])

    async def before_invoke(self, spec_name: str, scope: IdentityScope) -> ToolDecision:
        self.seen.append((spec_name, scope.customer_id))
        if self.effect == "deny":
            return ToolDecision(
                effect="deny",
                reason="policy_denied",
                policy_ids=("data-sensitivity-access",),
                rule_ids=("r-data-sensitivity-access",),
            )
        return ToolDecision(effect="allow", reason="no_binding")


# -- builder ----------------------------------------------------------------------------------


_compose = compose_tool_guard


def test_builder_installs_three_guards_over_the_governance_plane(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    parts = _compose(monkeypatch)
    assert parts.composed.registry.get("tool_guard").state == "ok"
    state = parts.composed.app.state
    guards = tool_guards(state)
    assert isinstance(guards, ToolGuards)
    assert isinstance(guards.copilot, PolicyToolGuard) and guards.copilot.point == "tool_call"
    assert isinstance(guards.mcp_server, PolicyToolGuard)
    assert guards.mcp_server.point == "mcp_server"
    assert isinstance(guards.mcp_client, McpClientGuard)
    extra = state.copilot_extra_ports
    assert isinstance(extra, GuardedExtraPorts) and extra.decision_hook is guards.copilot


async def test_the_installed_guard_decides_from_the_plane(monkeypatch: pytest.MonkeyPatch) -> None:
    """Nothing published in the plane: the real guard allows with ``no_binding``."""
    parts = _compose(monkeypatch)
    guards = tool_guards(parts.composed.app.state)
    assert guards is not None and guards.copilot is not None
    scope = await _scope(parts, gh.STEWARD)
    decision = await guards.copilot.before_invoke("search_catalog", scope)
    assert (decision.effect, decision.reason) == ("allow", "no_binding")


async def _scope(parts: Any, who: str) -> IdentityScope:
    state = parts.composed.app.state.authz
    claims = await state.authenticator.authenticate(parts.composed.auth(who)["Authorization"])
    derived = await state.scope_source.derive(claims)
    return derived.scope


async def test_builder_attaches_the_client_guard_to_the_shared_mcp_client(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with cf.harness() as external:
        parts = _compose(monkeypatch, mcp=external)
        guards = tool_guards(parts.composed.app.state)
        assert guards is not None and external.client.guarded
        assert isinstance(guards.mcp_client, McpClientGuard)
        disabled = _compose(monkeypatch, mcp=external, NS_TOOL_GUARD_ENABLED="false")
        assert disabled.composed.registry.get("tool_guard").state == "disabled"
        assert not external.client.guarded  # a rebuild with the switch off detaches it


def test_tool_guard_disabled_by_setting_attaches_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    parts = _compose(monkeypatch, NS_TOOL_GUARD_ENABLED="false")
    status = parts.composed.registry.get("tool_guard")
    assert status.state == "disabled" and not status.blocks_readiness
    state = parts.composed.app.state
    assert tool_guards(state) is None
    assert not isinstance(getattr(state, "copilot_extra_ports", None), GuardedExtraPorts)


def test_tool_guard_disabled_when_governance_is_off(monkeypatch: pytest.MonkeyPatch) -> None:
    parts = _compose(monkeypatch, NS_GOVPOLICY_ENABLED="false")
    assert parts.composed.registry.get("tool_guard").state == "disabled"
    assert tool_guards(parts.composed.app.state) is None


def test_governance_unavailable_for_another_reason_reports_failed_and_warns(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    # Invalid governance settings leave no plane and an off reason other than `setting_off`.
    with caplog.at_level("INFO", logger="neurosphere_api.runtime"):
        parts = _compose(monkeypatch, NS_GOVPOLICY_ENABLED="maybe")
    status = parts.composed.registry.get("tool_guard")
    assert (status.state, status.code) == ("failed", "governance_policy_unavailable")
    assert tool_guards(parts.composed.app.state) is None
    warned = [r for r in caplog.records if "tool_guard" in r.getMessage()]
    assert any(r.levelname == "WARNING" and "NOT enforced" in r.getMessage() for r in warned)


def test_invalid_settings_fail_the_component(monkeypatch: pytest.MonkeyPatch) -> None:
    parts = _compose(monkeypatch, NS_TOOL_GUARD_ENABLED="maybe")
    status = parts.composed.registry.get("tool_guard")
    assert (status.state, status.code) == ("failed", "tool_guard_settings_invalid")


def test_without_a_copilot_the_extra_ports_are_left_alone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    parts = _compose(monkeypatch, copilot=False)
    assert parts.composed.registry.get("tool_guard").state == "ok"
    assert getattr(parts.composed.app.state, "copilot_extra_ports", None) is None


# -- copilot over HTTP ------------------------------------------------------------------------


def _copilot(hook: Hook | None) -> Any:
    search = call("search_catalog", {"query": query_args("agent", domain=FINANCE)})
    done = say("Done [cite:r1].")
    http = make_http(ScriptedAdapter(search, done, search, done))
    if hook is not None:  # what the builder does after configure_copilot
        http.api.h.app.state.copilot_extra_ports = GuardedExtraPorts(decision_hook=hook)
    return http


def test_copilot_deny_ends_the_turn_and_the_tool_never_runs() -> None:
    hook = Hook("deny")
    http = _copilot(hook)
    events = http.ask(ALICE)
    names = [n for n, _ in events]
    assert names[-1] == "denied", names
    denied = DeniedEvent.model_validate(events[-1][1])
    assert denied.reason_code == "policy_denied"
    assert {"name": "search_catalog", "status": "refused"} in [d for n, d in events if n == "tool"]
    assert hook.seen == [("search_catalog", "contoso")]
    assert http.world.catalog.domains_asked == []  # the handler never ran


def test_copilot_allow_runs_the_tool_and_asks_every_call() -> None:
    hook = Hook("allow")
    http = _copilot(hook)
    events = http.ask(ALICE)
    assert {"name": "search_catalog", "status": "ok"} in [d for n, d in events if n == "tool"]
    assert hook.seen == [("search_catalog", "contoso")]
    http.ask(ALICE)  # a second turn asks again: nothing is cached from the first
    assert len(hook.seen) == 2


def test_copilot_without_a_guard_behaves_as_before() -> None:
    http = _copilot(None)
    events = http.ask(ALICE)
    assert {"name": "search_catalog", "status": "ok"} in [d for n, d in events if n == "tool"]


# -- MCP server -------------------------------------------------------------------------------


def _mcp(hook: Hook) -> Any:
    harness = cs.make_harness()
    harness.app.state.tool_guard = ToolGuards(copilot=None, mcp_server=hook, mcp_client=None)
    return harness


async def test_mcp_tool_call_deny_is_forbidden_and_the_tool_never_runs() -> None:
    hook = Hook("deny")
    harness = _mcp(hook)
    async with cs.mcp_session(harness) as client:
        result = await cs.call_tool(
            client, harness.token(cs.ALICE), "search_catalog", cs.query_args("agent")
        )
    error = cs.tool_error(result)
    assert (error["code"], error["reason"], error["status"]) == ("forbidden", "policy_denied", 403)
    assert hook.seen == [("search_catalog", cs.CUSTOMER)]
    assert harness.world.catalog.domains_asked == []


async def test_mcp_tool_call_allow_runs_and_every_request_asks() -> None:
    hook = Hook("allow")
    harness = _mcp(hook)
    async with cs.mcp_session(harness) as client:
        token = harness.token(cs.ALICE)
        first = await cs.call_tool(client, token, "search_catalog", cs.query_args("agent"))
        second = await cs.call_tool(client, token, "search_catalog", cs.query_args("agent"))
    assert cs.records(first) and cs.records(second)
    assert len(hook.seen) == 2


async def test_mcp_resource_read_through_the_registry_is_guarded() -> None:
    hook = Hook("deny")
    harness = _mcp(hook)
    async with cs.mcp_session(harness) as client:
        token = harness.token(cs.ALICE)
        recs = await cs.rpc(
            client, "resources/read", {"uri": "neurosphere://recommendations/recent"}, token=token
        )
        scope = await cs.rpc(
            client, "resources/read", {"uri": "neurosphere://scope/current"}, token=token
        )
    assert recs.json()["error"]["data"]["reason"] == "policy_denied"
    assert hook.seen == [("list_recommendations", cs.CUSTOMER)]
    assert "result" in scope.json()  # no tool runs for the scope summary: nothing to decide
