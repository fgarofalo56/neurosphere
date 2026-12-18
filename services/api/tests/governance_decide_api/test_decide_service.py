"""DecideService on in-memory twins (PRP-114 item 1, acceptance criteria 1, 3, 4 and 5)."""

from __future__ import annotations

import json
from typing import Any

import pytest
from decide_api_harness import (  # pyright: ignore[reportMissingImports]
    AGENT,
    ASSET,
    CUSTOMER,
    FINANCE_AGENT,
    FINANCE_ASSET,
    FINANCE_TOOL,
    FOREIGN_SOURCE_AGENT,
    PRODUCER,
    RETIRED_AGENT,
    SUPPORT,
    TOOL,
    build_world,
    decision_request,
    producer,
)
from neurosphere_core.errors import ForbiddenError, InvalidSchemaError, RateLimitedError

CORR = "corr-test0001"
_MATCH_KEYS = {"policy_id", "policy_version", "rule_id", "rule_kind", "effect"}


async def _decide(world: Any, **fields: Any) -> Any:
    return await world.service.decide(producer(), decision_request(**fields), correlation_id=CORR)


async def test_permitted_agent_is_decided_over_its_domain_only() -> None:
    world = await build_world()
    answer = await _decide(world)
    # gpt-5 breaks support-models (audit at sdk) and finance-models (enforce, other domain).
    assert answer.effect == "audit"
    assert [m.policy_id.root for m in answer.matches] == ["support-models"]
    for match in answer.matches:
        assert set(match.model_dump(mode="json")) == _MATCH_KEYS


async def test_enforce_binding_at_sdk_point_denies() -> None:
    world = await build_world()
    world.set_mode("enforce")
    answer = await _decide(world)
    assert answer.effect == "deny"
    assert answer.mode.root == "enforce"


async def test_compliant_model_is_allowed_and_writes_no_audit_record() -> None:
    world = await build_world()
    world.set_mode("enforce")
    model = {"model_name": "gpt-4o", "model_version": None, "deployment_id": None}
    answer = await _decide(world, model=model)
    assert answer.effect == "allow"
    assert answer.matches == []
    assert await world.records() == []
    assert world.counters.for_customer("commercial", CUSTOMER)[0].allow == 1


async def test_deny_writes_one_content_free_decide_record() -> None:
    world = await build_world()
    world.set_mode("enforce")
    answer = await _decide(world, request_ref="ref-001", data_asset_ids=[ASSET])
    assert answer.effect == "deny"
    records = await world.records()
    assert [r.operation for r in records] == ["govpolicy.decide"]
    record = records[0]
    assert record.correlation_id == CORR
    assert record.actor.principal_pseudonym == "producer." + PRODUCER
    assert record.subject is not None
    assert record.subject.target.canonical_id == AGENT
    detail = record.outcome.detail if record.outcome else ""
    assert detail == "effect=deny:ref=ref-001:rules=support-models-rule"
    raw = json.dumps(record.model_dump(mode="json"))
    assert "gpt-5" not in raw and ASSET not in raw


async def test_audit_mode_would_deny_writes_a_record() -> None:
    world = await build_world()
    await _decide(world)
    records = await world.records()
    assert len(records) == 1
    detail = records[0].outcome.detail if records[0].outcome else ""
    assert detail.startswith("effect=audit_would_deny:ref=none")


async def test_guid_shaped_request_ref_is_hashed_in_the_record() -> None:
    world = await build_world()
    await _decide(world, request_ref="0f0e0d0c-0b0a-4908-8706-050403020100")
    detail = (await world.records())[0].outcome
    assert detail is not None and detail.detail is not None
    assert ":ref=h-" in detail.detail


@pytest.mark.parametrize("agent", [FOREIGN_SOURCE_AGENT, FINANCE_AGENT])
async def test_agent_of_a_source_the_producer_lacks_is_not_permitted(agent: str) -> None:
    world = await build_world()
    with pytest.raises(ForbiddenError) as caught:
        await _decide(world, agent_id=agent)
    assert caught.value.reason == "subject_not_permitted"


async def test_no_agent_named_is_not_permitted() -> None:
    world = await build_world()
    with pytest.raises(ForbiddenError) as caught:
        await _decide(world, agent_id=None, tool_id=TOOL)
    assert caught.value.reason == "subject_not_permitted"


@pytest.mark.parametrize(
    "agent",
    [
        "commercial:acme:src-support:agent:never-registered",
        RETIRED_AGENT,
    ],
)
async def test_unregistered_agent_of_an_own_source_gets_audit(agent: str) -> None:
    world = await build_world()
    world.set_mode("enforce")
    answer = await _decide(world, agent_id=agent)
    assert answer.effect == "audit"
    assert answer.matches == []
    assert [c.root for c in answer.reason_codes] == ["agent_not_registered"]
    assert await world.records() == []


async def test_out_of_domain_subjects_are_ignored_and_counted() -> None:
    world = await build_world()
    answer = await _decide(
        world,
        tool_id=FINANCE_TOOL,
        data_asset_ids=[ASSET, FINANCE_ASSET, "commercial:acme:neurosphere:grounding_source:none"],
    )
    codes = [c.root for c in answer.reason_codes]
    assert codes[:2] == ["subject_out_of_scope", "subject_out_of_scope_3"]


async def test_in_domain_subjects_add_no_out_of_scope_code() -> None:
    world = await build_world()
    answer = await _decide(world, tool_id=TOOL, data_asset_ids=[ASSET])
    assert all(not c.root.startswith("subject_out_of_scope") for c in answer.reason_codes)


async def test_only_the_sdk_point_is_answered() -> None:
    world = await build_world()
    with pytest.raises(InvalidSchemaError) as caught:
        await _decide(world, decision_point="gateway")
    assert caught.value.reason == "decision_point_unsupported"


async def test_rate_limit_is_per_producer_and_counts() -> None:
    world = await build_world(rate_per_minute=2)
    await _decide(world)
    await _decide(world)
    with pytest.raises(RateLimitedError) as caught:
        await _decide(world)
    assert caught.value.retry_after_seconds is not None and caught.value.retry_after_seconds >= 1
    other = producer(producer_id="prod-other")
    answer = await world.service.decide(other, decision_request(), correlation_id=CORR)
    assert answer.effect == "audit"
    row = world.counters.for_customer("commercial", CUSTOMER)
    assert {r.producer_id: r.rate_limited for r in row} == {"prod-other": 0, PRODUCER: 1}


async def test_counters_never_list_another_customer() -> None:
    world = await build_world()
    await _decide(world)
    assert world.counters.for_customer("commercial", "other-customer") == []
    assert world.counters.for_customer("government", CUSTOMER) == []


async def test_status_view_reports_the_contract_defaults() -> None:
    world = await build_world()
    await _decide(world)

    class _Scope:
        cloud = "commercial"
        customer_id = CUSTOMER

    view = world.service.status(_Scope())  # type: ignore[arg-type]
    assert view.rate_limit_per_minute == 600
    assert view.sdk_failure_mode == "fail_open"
    assert view.advisory is True
    assert [p.producer_id for p in view.producers] == [PRODUCER]
    assert SUPPORT not in view.model_dump_json()
