"""PRP-116 criteria 1, 2, 3 and 5 on in-memory stores and fakes (item 2)."""

from __future__ import annotations

import json
from datetime import timedelta
from typing import Any

import pytest
from neurosphere_core.copilot.tools import ToolBudgetError, ToolPermissionError
from neurosphere_core.copilot.tools.governance_models import (
    EXPLANATION_TEMPLATES,
    INTERACTION_TOOL_FIELDS,
)
from neurosphere_core.errors import InvalidSchemaError

from .gov_tools_world import (
    AUDITOR,
    D1,
    D2,
    EXPIRED,
    NO_ROLE,
    NOW,
    OTHER_CUSTOMER,
    OUTSIDER,
    STEWARD,
    VIEWER,
    World,
    build_world,
    interaction,
)


@pytest.fixture
async def world() -> World:
    return await build_world()


# -- list_policies / list_violations -------------------------------------------------------------


async def test_list_policies_returns_only_readable_domains_with_citations(world: World) -> None:
    result = await world.registry().invoke("list_policies", {}, VIEWER)
    assert [r.data["domain_id"] for r in result.records] == [D1]
    assert [c.record_id for c in result.citations] == [r.record_id for r in result.records]
    assert result.records[0].record_id == "pii-governance"
    assert "created_by" not in result.records[0].data
    assert result.domain_ids == (D1,)


async def test_list_policies_filters_and_clamps(world: World) -> None:
    reg = world.registry()
    none = await reg.invoke("list_policies", {"status": "published"}, STEWARD)
    assert none.records == ()
    clamped = await reg.invoke("list_policies", {"limit": 500}, STEWARD)
    assert clamped.truncated is True
    with pytest.raises(InvalidSchemaError):
        await reg.invoke("list_policies", {"limit": 0}, STEWARD)


async def test_list_violations_is_scope_filtered(world: World) -> None:
    reg = world.registry()
    mine = await reg.invoke("list_violations", {}, STEWARD)
    assert [r.record_id for r in mine.records] == [world.pii_violation]
    theirs = await reg.invoke("list_violations", {}, OUTSIDER)
    assert [r.record_id for r in theirs.records] == [world.d2_violation]
    row = mine.records[0].data
    assert row["domain_id"] == D1 and row["evidence_count"] == 1
    filtered = await reg.invoke("list_violations", {"rule_kind": "residency"}, STEWARD)
    assert filtered.records == ()


@pytest.mark.parametrize("tool", ["list_policies", "list_violations"])
@pytest.mark.parametrize("scope", [NO_ROLE, OTHER_CUSTOMER], ids=["no-role", "other-customer"])
async def test_without_govpolicy_read_is_refused(world: World, tool: str, scope: Any) -> None:
    reg = world.registry()
    if scope is OTHER_CUSTOMER:
        # Holds govpolicy.read in its own customer's domain: sees nothing of acme.
        result = await reg.invoke(tool, {}, scope)
        assert result.records == ()
        return
    with pytest.raises(ToolPermissionError):
        await reg.invoke(tool, {}, scope)


@pytest.mark.parametrize("key", ["domain_id", "customer_id", "scope", "tenant", "Domain-Ids"])
async def test_scope_shaped_arguments_are_refused(world: World, key: str) -> None:
    with pytest.raises(Exception) as info:
        await world.registry().invoke("list_violations", {key: D2}, STEWARD)
    assert getattr(info.value, "reason", None) == "scope_argument_refused"


# -- explain_violation ---------------------------------------------------------------------------


async def test_explain_violation_returns_rule_params_and_fixed_template(world: World) -> None:
    result = await world.registry().invoke(
        "explain_violation", {"violation_id": world.pii_violation}, VIEWER
    )
    (record,) = result.records
    data = record.data
    assert data["explanation"] == EXPLANATION_TEMPLATES[str(data["rule_kind"])]
    assert isinstance(data["rule_params"], dict) and data["rule_params"]
    assert data["evidence"][0]["evidence_kind"] == "interaction_record"  # type: ignore[index]
    assert data["occurrence_count"] == 1 and data["exception_status"] == "none"
    assert {"first_seen_at", "last_seen_at", "subject"} <= set(data)


@pytest.mark.parametrize("violation", ["d2", "unknown"], ids=["out-of-scope", "missing"])
async def test_out_of_scope_violation_looks_missing(world: World, violation: str) -> None:
    vid = world.d2_violation if violation == "d2" else "0f0f0f0f-0f0f-4f0f-8f0f-0f0f0f0f0f0f"
    result = await world.registry().invoke("explain_violation", {"violation_id": vid}, STEWARD)
    assert result.records == () and result.citations == ()


# -- search_interactions -------------------------------------------------------------------------


async def test_search_interactions_projects_the_allowlist_only(world: World) -> None:
    result = await world.registry().invoke(
        "search_interactions", {"detected_category": "us_ssn"}, VIEWER
    )
    assert len(result.records) == 1
    data = result.records[0].data
    assert tuple(data) == INTERACTION_TOOL_FIELDS
    dumped = json.dumps(result.model_dump(mode="json"))
    for leaked in ("content_ref", "pointer", "principal_id", "kek_uri", "entra:person"):
        assert leaked not in dumped, leaked
    assert data["findings_summary"] == [{"category": "us_ssn", "count": 2, "action": "replaced"}]
    assert data["part_kinds"] == [{"part": "prompt", "char_count": 40}]


async def test_search_interactions_needs_data_read_and_stays_in_scope(world: World) -> None:
    reg = world.registry()
    with pytest.raises(ToolPermissionError):
        await reg.invoke("search_interactions", {}, AUDITOR)  # auditors hold no data.read
    result = await reg.invoke("search_interactions", {}, VIEWER)
    assert {str(r.data["domain_id"]) for r in result.records} == {D1}
    assert [d for d, _ in world.interactions.calls] == [D1]


async def test_search_interactions_window_and_row_bounds(world: World) -> None:
    reg = world.registry()
    wide = {"since": (NOW - timedelta(days=31)).isoformat(), "until": NOW.isoformat()}
    with pytest.raises(ToolBudgetError) as info:
        await reg.invoke("search_interactions", wide, VIEWER)
    assert info.value.reason == "window_too_wide"
    naive = {"since": "2026-11-30T00:00:00", "until": "2026-12-01T00:00:00"}
    with pytest.raises(ToolBudgetError):
        await reg.invoke("search_interactions", naive, VIEWER)
    world.interactions.records = [interaction(D1) for _ in range(70)]
    capped = await reg.invoke("search_interactions", {"limit": 500}, VIEWER)
    assert len(capped.records) == 50 and capped.truncated is True
    assert world.interactions.calls[-1][1].limit == 50


async def test_search_interactions_drops_foreign_records_from_the_port(world: World) -> None:
    foreign = interaction(D1, customer_id="globex", domain_id=D1.replace(":acme:", ":globex:"))
    world.interactions.records = [foreign, interaction(D1)]

    async def leaky(scope: Any, domain_id: str, query: Any) -> list[Any]:
        return list(world.interactions.records)  # ignores the domain on purpose

    world.interactions.search = leaky  # type: ignore[method-assign]
    result = await world.registry().invoke("search_interactions", {}, VIEWER)
    assert len(result.records) == 1


# -- get_governance_trail ------------------------------------------------------------------------


async def test_trail_requires_audit_read_and_cites_chain_verified(world: World) -> None:
    reg = world.registry()
    with pytest.raises(ToolPermissionError):
        await reg.invoke("get_governance_trail", {"violation_id": world.pii_violation}, VIEWER)
    result = await reg.invoke(
        "get_governance_trail", {"violation_id": world.pii_violation}, AUDITOR
    )
    (record,) = result.records
    assert record.data["chain_verified"] is True
    steps = record.data["steps"]
    assert isinstance(steps, list) and len(steps) == 10
    assert set(steps[0]) == {"step", "status", "at", "audit_ids", "refs"}  # type: ignore[arg-type]
    assert "actor" not in json.dumps(record.data)


async def test_trail_out_of_scope_and_expired_assignment_look_missing(world: World) -> None:
    reg = world.registry()
    other = await reg.invoke("get_governance_trail", {"violation_id": world.d2_violation}, AUDITOR)
    assert other.records == () and world.trail.calls == []
    # EXPIRED's auditor assignment ended: no audit.read anywhere.
    with pytest.raises(ToolPermissionError):
        await reg.invoke("get_governance_trail", {"violation_id": world.pii_violation}, EXPIRED)


# -- registration --------------------------------------------------------------------------------


def test_tools_without_ports_are_not_registered(world: World) -> None:
    reg = world.registry(interactions=None, trail=None)
    assert "search_interactions" not in reg.names
    assert "get_governance_trail" not in reg.names
    assert "list_policies" in reg.names
    bare = world.registry(policies=None, violations=None, bindings=None, exceptions=None)
    assert set(bare.names) == {"search_interactions"}
