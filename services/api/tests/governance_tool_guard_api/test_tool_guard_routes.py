"""PRP-113 item 5: ``GET /api/v1/governance/enforcement/tools/domains/{domain}/...``.

* ``bindings`` lists the domain's ``tool_call``, ``mcp_server`` and ``mcp_client`` bindings (not
  ``sdk`` or gateway ones) with the capability statement and the last-24h counts at the point;
* ``decisions/summary`` counts by effect, point and tool in the domain over 24 hours, never an
  argument, never a decision of another domain or customer;
* both need ``govpolicy.read`` in the path domain and audit the read; ``guard_state`` is
  ``disabled`` when the guard is switched off.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import govpolicy_api_harness as gh  # pyright: ignore[reportMissingImports]
import pytest
from neurosphere_api.governance.enforcement.tools.state import tool_guards
from neurosphere_core.governance.enforcement.tools import DecisionEntry, ToolGuardCounters
from tool_guard_api_harness import patch_governance_builder  # pyright: ignore[reportMissingImports]

BASE = "/api/v1/governance/enforcement/tools"
STATEMENT = "blocks NeuroSphere's own tool calls only"
PID = "tool-pii"


def _world(monkeypatch: pytest.MonkeyPatch, **env: str) -> Any:
    patch_governance_builder(monkeypatch)
    return gh.GovWorld.build(monkeypatch, **env)


def _get(world: Any, who: str, path: str) -> Any:
    return world.client.get(BASE + path, headers=world.auth(who))


async def _publish(world: Any) -> None:
    created = world.create(policy_id=PID, rules=[gh.rule("pii-read", "data_sensitivity_access")])
    assert created.status_code == 201, created.text
    stored = await world.plane.policies.get(gh.CUSTOMER, PID)
    assert stored is not None
    await world.publish_directly(await world.scope_of(gh.STEWARD), stored)


def _counters(world: Any) -> ToolGuardCounters:
    guards = tool_guards(world.composed.app.state)
    assert guards is not None and isinstance(guards.counters, ToolGuardCounters)
    return guards.counters


def _entry(world: Any, point: str, tool: str, effect: str, *domains: str, **over: Any) -> None:
    values: dict[str, Any] = {
        "at": world.now() - timedelta(hours=1),
        "cloud": "commercial",
        "customer_id": gh.CUSTOMER,
        "point": point,
        "tool": tool,
        "effect": effect,
        "domain_ids": frozenset(domains),
    }
    values.update(over)
    _counters(world).recent.append(DecisionEntry(**values))


async def test_bindings_lists_the_three_guard_points_with_the_statement(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = _world(monkeypatch)
    empty = _get(world, gh.STEWARD, f"/domains/{gh.FINANCE}/bindings")
    assert empty.status_code == 200, empty.text
    assert empty.json() == {"guard_state": "active", "statement": STATEMENT, "items": []}
    await _publish(world)
    _entry(world, "tool_call", "search_catalog", "audit", gh.FINANCE)
    _entry(world, "tool_call", "search_catalog", "audit", gh.OPERATIONS)
    body = _get(world, gh.STEWARD, f"/domains/{gh.FINANCE}/bindings").json()
    points = sorted(i["binding"]["point"] for i in body["items"])
    assert points == ["mcp_client", "mcp_server", "tool_call"]  # not sdk
    for item in body["items"]:
        assert item["statement"] == STATEMENT
        assert item["binding"]["mode"] == "audit"
        assert item["capability"]["can_block"] is True
        assert item["capability"]["owning_prp"] == "PRP-113"
    by_point = {i["binding"]["point"]: i["last_24h"] for i in body["items"]}
    assert by_point["tool_call"] == {"allow": 0, "audit": 1, "deny": 0}
    assert by_point["mcp_server"] == {"allow": 0, "audit": 0, "deny": 0}
    assert "govtools.binding_list" in world.operations()


async def test_summary_counts_by_effect_point_and_tool_in_the_domain_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = _world(monkeypatch)
    _entry(world, "tool_call", "search_catalog", "deny", gh.FINANCE)
    _entry(world, "tool_call", "search_catalog", "deny", gh.FINANCE, gh.OPERATIONS)
    _entry(world, "mcp_server", "get_cost_summary", "audit", gh.FINANCE)
    _entry(world, "mcp_client", "mcp-x/lookup", "allow", gh.FINANCE)
    _entry(world, "tool_call", "search_catalog", "deny", gh.OPERATIONS)  # other domain
    _entry(world, "tool_call", "search_catalog", "deny", gh.FINANCE, customer_id="fabrikam")
    _entry(world, "tool_call", "search_catalog", "deny", gh.FINANCE, cloud="government")
    old = world.now() - timedelta(hours=25)
    _entry(world, "tool_call", "search_catalog", "deny", gh.FINANCE, at=old)  # outside 24 h
    response = _get(world, gh.STEWARD, f"/domains/{gh.FINANCE}/decisions/summary")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["domain_id"] == gh.FINANCE
    assert (body["window_hours"], body["guard_state"], body["source"]) == (24, "active", "process")
    assert body["items"] == [
        {"point": "mcp_client", "tool": "mcp-x/lookup", "effect": "allow", "count": 1},
        {"point": "mcp_server", "tool": "get_cost_summary", "effect": "audit", "count": 1},
        {"point": "tool_call", "tool": "search_catalog", "effect": "deny", "count": 2},
    ]
    assert "govtools.decision_summary" in world.operations()


@pytest.mark.parametrize("path", ["/bindings", "/decisions/summary"])
def test_a_domain_outside_the_scope_is_refused(monkeypatch: pytest.MonkeyPatch, path: str) -> None:
    world = _world(monkeypatch)
    response = _get(world, gh.OPS_STEWARD, f"/domains/{gh.FINANCE}{path}")
    assert response.status_code == 403, response.text
    anonymous = world.client.get(BASE + f"/domains/{gh.FINANCE}{path}")
    assert anonymous.status_code == 401


def test_guard_switched_off_reports_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    world = _world(monkeypatch, NS_TOOL_GUARD_ENABLED="false")
    bindings = _get(world, gh.STEWARD, f"/domains/{gh.FINANCE}/bindings").json()
    summary = _get(world, gh.STEWARD, f"/domains/{gh.FINANCE}/decisions/summary").json()
    assert bindings["guard_state"] == "disabled"
    assert (summary["guard_state"], summary["items"]) == ("disabled", [])
