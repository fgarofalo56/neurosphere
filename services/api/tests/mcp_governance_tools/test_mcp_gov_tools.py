"""PRP-116 item 5: the governance tools over the PRP-22 MCP server.

* tools/list offers each governance tool only to callers holding its permission somewhere;
* reads return only rows in the server-derived scope; scope-shaped arguments are refused;
* the two drafts draft only (channel ``mcp``), rechecking ``action.propose`` on the record's own
  domain; nothing approves, confirms or executes;
* governance off -> 503 ``capability_unavailable`` at call time, the rest of MCP unaffected;
* every MCP tool call writes one ``mcp.tool_call`` audit record without argument values.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

from mcp_gov_harness import (  # pyright: ignore[reportMissingImports]
    ALICE,
    CAROL,
    CUSTOMER,
    DAVE,
    ERIN,
    FINANCE,
    OPERATIONS,
    GovWorld,
    cs,
    make_gov_world,
    mcp_tool_records,
)
from neurosphere_api.mcp.server.tools import (
    GOVERNANCE_DRAFT_TOOL_NAMES,
    GOVERNANCE_READ_TOOL_NAMES,
)

GOVERNANCE = {*GOVERNANCE_READ_TOOL_NAMES, *GOVERNANCE_DRAFT_TOOL_NAMES}


@dataclass
class Open:
    """One MCP session (the SDK session manager runs once per server instance)."""

    world: GovWorld
    client: Any

    async def names(self, who: str) -> set[str]:
        response = await cs.rpc(self.client, "tools/list", token=self.world.harness.token(who))
        assert response.status_code == 200, response.text
        return {t["name"] for t in response.json()["result"]["tools"]}

    async def call(self, who: str, tool: str, args: dict[str, Any]) -> dict[str, Any]:
        return await cs.call_tool(self.client, self.world.harness.token(who), tool, args)


@asynccontextmanager
async def opened(*, install: bool = True) -> AsyncIterator[Open]:
    world = await make_gov_world(install=install)
    async with cs.mcp_session(world.harness) as client:
        yield Open(world, client)


async def test_tools_list_offers_governance_tools_by_permission() -> None:
    async with opened() as mcp:
        alice = await mcp.names(ALICE)
        carol = await mcp.names(CAROL)
        dave = await mcp.names(DAVE)
    assert alice >= GOVERNANCE
    assert "search_interactions" not in alice  # not bound over MCP yet (follow-up issue)
    assert set(GOVERNANCE_READ_TOOL_NAMES) <= carol
    assert not set(GOVERNANCE_DRAFT_TOOL_NAMES) & carol
    assert not GOVERNANCE & dave


async def test_list_violations_is_scoped_to_the_derived_domains() -> None:
    async with opened() as mcp:
        alice = cs.records(await mcp.call(ALICE, "list_violations", {}))
        erin = cs.records(await mcp.call(ERIN, "list_violations", {}))
    assert {r["data"]["domain_id"] for r in alice} == {FINANCE}
    assert {r["data"]["domain_id"] for r in erin} == {FINANCE, OPERATIONS}


async def test_explain_out_of_scope_violation_reads_nothing() -> None:
    async with opened() as mcp:
        world = mcp.world
        mine = cs.records(
            await mcp.call(ALICE, "explain_violation", {"violation_id": world.finance_violation})
        )
        theirs = await mcp.call(
            ALICE, "explain_violation", {"violation_id": world.operations_violation}
        )
    assert len(mine) == 1 and mine[0]["data"]["domain_id"] == FINANCE
    assert cs.records(theirs) == []


async def test_scope_shaped_arguments_are_refused() -> None:
    async with opened() as mcp:
        for key, value in (("domain_id", OPERATIONS), ("customer_id", "fabrikam")):
            result = await mcp.call(ALICE, "list_violations", {key: value})
            assert cs.tool_error(result)["reason"] == "scope_argument_refused"


async def test_mode_change_drafts_through_the_action_plane_on_channel_mcp() -> None:
    async with opened() as mcp:
        binding = mcp.world.binding_ids["tool_call"]
        result = await mcp.call(
            ALICE, "draft_enforcement_mode_change", {"binding_id": binding, "mode": "enforce"}
        )
    (row,) = cs.records(result)
    assert row["data"]["next_step"] == "confirm_in_ui"
    stored = await mcp.world.harness.api.intents.get(CUSTOMER, FINANCE, row["data"]["intent_id"])
    assert stored is not None
    assert stored.intent.state.root == "drafted"
    assert stored.intent.channel == "mcp"
    assert stored.intent.action_kind == "enforcement_mode_change"


async def test_drafts_recheck_action_propose_on_the_records_domain() -> None:
    async with opened() as mcp:
        world = mcp.world
        binding = world.binding_ids["tool_call"]
        viewer = await mcp.call(
            CAROL, "draft_enforcement_mode_change", {"binding_id": binding, "mode": "off"}
        )
        # ERIN proposes in OPERATIONS only; the violation lives in FINANCE.
        args = {"violation_id": world.finance_violation, "reason_code": "m_window"}
        erin = await mcp.call(ERIN, "request_policy_exception", {**args, "expiry_days": 7})
    assert cs.tool_error(viewer)["reason"] == "permission_denied"
    assert cs.tool_error(erin)["reason"] == "permission_denied"
    assert world.requester.calls == []


async def test_exception_request_reaches_the_hitl_service_on_channel_mcp() -> None:
    async with opened() as mcp:
        world = mcp.world
        args = {"violation_id": world.finance_violation, "reason_code": "m_window"}
        result = await mcp.call(ALICE, "request_policy_exception", {**args, "expiry_days": 7})
    (row,) = cs.records(result)
    assert row["data"]["next_step"] == "decide_in_review_queue"
    ((request, channel, _correlation),) = world.requester.calls
    assert channel == "mcp" and request.domain_id == FINANCE


async def test_governance_off_is_503_and_leaves_the_other_tools_working() -> None:
    async with opened(install=False) as mcp:
        error = cs.tool_error(await mcp.call(ALICE, "list_policies", {}))
        catalog = await mcp.call(ALICE, "search_catalog", cs.query_args("agent"))
    assert (error["status"], error["reason"]) == (503, "capability_unavailable")
    assert cs.records(catalog)


async def test_every_mcp_tool_call_is_audited_without_argument_values() -> None:
    async with opened() as mcp:
        violation = mcp.world.finance_violation
        await mcp.call(ALICE, "explain_violation", {"violation_id": violation})
        await mcp.call(ALICE, "list_violations", {"domain_id": OPERATIONS})  # refused
        await mcp.call(ALICE, "search_catalog", cs.query_args("agent"))
    records = await mcp_tool_records(mcp.world.harness.api.audit)
    assert len(records) == 3
    assert {r.channel for r in records} == {"mcp"}
    dumped = json.dumps([r.model_dump(mode="json") for r in records])
    assert violation not in dumped
    assert OPERATIONS not in dumped
