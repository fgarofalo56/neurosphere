"""PRP-116 criterion 6: the two governance draft tools draft only (item 3)."""

from __future__ import annotations

from datetime import timedelta

import pytest
from neurosphere_core.copilot.tools import ToolPermissionError
from neurosphere_core.copilot.tools.governance_drafts import JUSTIFICATION_BY_CHANNEL
from neurosphere_core.errors import ForbiddenError, InvalidSchemaError
from neurosphere_core.governance.policy import (
    ENFORCEMENT_MODE_CHANGE_KIND,
    parse_mode_change_diff,
)

from .gov_tools_world import (
    ANALYST,
    D1,
    D2,
    NOW,
    OUTSIDER,
    STEWARD,
    VIEWER,
    World,
    build_world,
    make_scope,
)

#: Proposes in D2 only; merely reads D1.
SPLIT = make_scope("6", [("viewer", [D1], None), ("analyst", [D2], None)])


@pytest.fixture
async def world() -> World:
    return await build_world()


# -- request_policy_exception --------------------------------------------------------------------


async def test_exception_request_goes_to_the_hitl_service_and_never_approves(world: World) -> None:
    args: dict[str, object] = {"violation_id": world.pii_violation, "reason_code": "m_window"}
    args["expiry_days"] = 7
    result = await world.registry().invoke("request_policy_exception", args, ANALYST)
    (record,) = result.records
    assert record.data["next_step"] == "decide_in_review_queue"
    assert record.data["status"] == "requested"
    (call,) = world.requester.calls
    request, channel, correlation = call
    assert (request.domain_id, request.violation_id) == (D1, world.pii_violation)
    assert request.justification_code == "m_window"
    assert request.justification_text == JUSTIFICATION_BY_CHANNEL["chat"]
    assert request.expires_at == NOW + timedelta(days=7)
    assert (channel, correlation) == ("chat", "corr-gov-test")
    assert result.domain_ids == (D1,)


async def test_exception_request_needs_action_propose(world: World) -> None:
    args = {"violation_id": world.pii_violation, "reason_code": "x_reason", "expiry_days": 7}
    with pytest.raises(ToolPermissionError):
        await world.registry().invoke("request_policy_exception", args, VIEWER)
    assert world.requester.calls == []


async def test_exception_request_rechecks_on_the_violations_own_domain(world: World) -> None:
    """Holding action.propose in ANOTHER domain is not enough (execution-time recheck)."""
    args = {"violation_id": world.pii_violation, "reason_code": "x_reason", "expiry_days": 7}
    with pytest.raises(ToolPermissionError):
        await world.registry().invoke("request_policy_exception", args, SPLIT)
    assert world.requester.calls == []


async def test_exception_request_out_of_scope_is_refused_like_missing(world: World) -> None:
    for vid in (world.d2_violation, "0f0f0f0f-0f0f-4f0f-8f0f-0f0f0f0f0f0f"):
        args = {"violation_id": vid, "reason_code": "x_reason", "expiry_days": 7}
        with pytest.raises(ForbiddenError) as info:
            await world.registry().invoke("request_policy_exception", args, STEWARD)
        assert info.value.reason == "target_out_of_scope"
    assert world.requester.calls == []


async def test_exception_request_refuses_free_text_and_bad_codes(world: World) -> None:
    reg = world.registry()
    base = {"violation_id": world.pii_violation, "expiry_days": 7}
    with pytest.raises(ForbiddenError):  # undeclared argument
        await reg.invoke(
            "request_policy_exception",
            {**base, "reason_code": "ok", "justification_text": "x"},
            ANALYST,
        )
    with pytest.raises(InvalidSchemaError):
        await reg.invoke("request_policy_exception", {**base, "reason_code": "Not A Code"}, ANALYST)


# -- draft_enforcement_mode_change ---------------------------------------------------------------


async def test_mode_change_drafts_an_intent_with_the_prp105_grammar(world: World) -> None:
    binding = world.binding_ids["tool_call"]
    result = await world.registry().invoke(
        "draft_enforcement_mode_change", {"binding_id": binding, "mode": "enforce"}, STEWARD
    )
    (record,) = result.records
    assert record.data["next_step"] == "confirm_in_ui"
    assert record.data["current_mode"] == "audit" and record.data["proposed_mode"] == "enforce"
    ((request, domain),) = world.drafter.requests
    assert domain == D1
    assert request.action_kind == ENFORCEMENT_MODE_CHANGE_KIND
    assert request.channel == "chat"
    assert request.idempotency_key.startswith("chat-")
    parsed = parse_mode_change_diff(request.proposed_diff)  # PRP-108 executes this grammar
    assert (parsed.current_mode, parsed.mode) == ("audit", "enforce")
    assert request.target.entity_type == "enforcement_binding"
    assert request.target.canonical_id.endswith(binding)


async def test_mode_change_channel_follows_the_registry(world: World) -> None:
    binding = world.binding_ids["tool_call"]
    await world.registry("mcp").invoke(
        "draft_enforcement_mode_change", {"binding_id": binding, "mode": "off"}, STEWARD
    )
    ((request, _),) = world.drafter.requests
    assert request.channel == "mcp" and request.idempotency_key.startswith("mcp-")


async def test_enforce_is_refused_where_the_point_cannot_block(world: World) -> None:
    reg = world.registry()
    for point in ("sdk", "budget"):
        with pytest.raises(ForbiddenError) as info:
            await reg.invoke(
                "draft_enforcement_mode_change",
                {"binding_id": world.binding_ids[point], "mode": "enforce"},
                STEWARD,
            )
        assert info.value.reason == "point_cannot_enforce"
    with pytest.raises(InvalidSchemaError):  # unchanged mode
        await reg.invoke(
            "draft_enforcement_mode_change",
            {"binding_id": world.binding_ids["sdk"], "mode": "audit"},
            STEWARD,
        )
    assert world.drafter.requests == []


async def test_mode_change_domain_comes_from_the_binding(world: World) -> None:
    reg = world.registry()
    args = {"binding_id": world.binding_ids["tool_call"], "mode": "off"}
    with pytest.raises(ToolPermissionError):
        await reg.invoke("draft_enforcement_mode_change", args, VIEWER)
    with pytest.raises(ToolPermissionError):  # proposes in D2, binding lives in D1
        await reg.invoke("draft_enforcement_mode_change", args, SPLIT)
    with pytest.raises(ForbiddenError) as info:  # no role in D1 at all
        await reg.invoke("draft_enforcement_mode_change", args, OUTSIDER)
    assert info.value.reason == "target_out_of_scope"
    with pytest.raises(ForbiddenError) as unknown:
        await reg.invoke(
            "draft_enforcement_mode_change", {"binding_id": "b-unknown", "mode": "off"}, STEWARD
        )
    assert unknown.value.reason == "target_out_of_scope"
    assert world.drafter.requests == []


def test_no_tool_confirms_approves_or_executes(world: World) -> None:
    for name in world.registry().names:
        assert not any(word in name for word in ("confirm", "approve", "execute", "apply"))
