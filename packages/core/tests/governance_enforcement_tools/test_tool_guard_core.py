"""``PolicyToolGuard`` and ``McpClientGuard`` over PRP-105's real engine (PRP-113 item 2).

Criteria 1, 2, 3, 4 (client part), 5, 6, 8 and 9 on in-memory stores; the failure modes of
criterion 7 are in ``test_tool_guard_failure_modes.py``.
"""

from __future__ import annotations

from typing import Any

import pytest
from neurosphere_contracts.actions.v1.target_ref import TargetRef
from neurosphere_core.governance.enforcement.tools import (
    McpClientGuard,
    builtin_tool_subject,
)

from .tool_guard_support import (
    CONTROL,
    DOMAIN_A,
    EXTERNAL,
    SCOPE_A,
    SERVER,
    TOOL,
    TOOL_ID,
    WORKER_ID,
    GuardWorld,
    approve_exception,
    guard_world,
    publish,
    scope_for,
    set_mode,
)

PID = "data-sensitivity-access"
RULE = "r-data-sensitivity-access"
OTHER = "get_cost_summary"
OTHER_ID = builtin_tool_subject("commercial", "acme", OTHER).tool_id or ""


async def _published(point_modes: dict[str, str] | None = None, **kwargs: Any) -> GuardWorld:
    w = await guard_world(**kwargs)
    await publish(w.engine, "data_sensitivity_access")
    for point, mode in (point_modes or {}).items():
        await set_mode(w.engine, PID, point, mode)
    return w


async def _set_binding(w: GuardWorld, binding_id: str, mode: str) -> None:
    stored = next(
        b for b in await w.engine.bindings.list("acme") if b.binding.binding_id.root == binding_id
    )
    await w.engine.bindings.set_mode(
        "acme",
        binding_id,
        mode,
        if_match=stored.etag,
        updated_by=WORKER_ID,  # type: ignore[arg-type]
    )


async def test_no_binding_allows_without_a_decision_or_a_record() -> None:
    """Criterion 1: nothing published, so nothing is decided and nothing is recorded."""
    w = await guard_world()
    decision = await w.guard().before_invoke(TOOL, SCOPE_A)
    assert (decision.effect, decision.reason) == ("allow", "no_binding")
    assert w.policies.calls == [] and w.exceptions.calls == []  # decide never ran
    assert w.recorder.records == [] and await w.engine.operations() == []


async def test_audit_binding_runs_and_records_a_would_deny() -> None:
    """Criterion 2: audit mode, the rule matches the tool's reads edge to a PII source."""
    w = await _published()
    decision = await w.guard().before_invoke(TOOL, SCOPE_A)
    assert decision.effect == "audit"
    assert (decision.policy_ids, decision.rule_ids) == ((PID,), (RULE,))
    (record,) = w.recorder.records
    assert (record.effect, record.point, record.subject.tool_id, record.rule_ids) == (
        "audit",
        "tool_call",
        TOOL_ID,
        (RULE,),
    )
    assert w.counters.decisions == {("audit", "tool_call"): 1}


async def test_enforce_binding_denies_with_policy_and_rule_ids_only() -> None:
    """Criterion 3: the same binding moved to enforce through ``set_mode``."""
    w = await _published({"tool_call": "enforce"})
    decision = await w.guard().before_invoke(TOOL, SCOPE_A)
    assert (decision.effect, decision.reason) == ("deny", "policy_denied")
    assert (decision.policy_ids, decision.rule_ids) == ((PID,), (RULE,))
    assert [r.effect for r in w.recorder.records] == ["deny"]


async def test_each_point_reads_only_its_own_bindings() -> None:
    """Criterion 4: enforce at ``mcp_server`` does not touch ``tool_call`` and vice versa."""
    w = await _published({"mcp_server": "enforce"})
    assert (await w.guard("tool_call").before_invoke(TOOL, SCOPE_A)).effect == "audit"
    assert (await w.guard("mcp_server").before_invoke(TOOL, SCOPE_A)).effect == "deny"


async def test_mcp_client_guard_decides_the_server_scoped_tool() -> None:
    """Criterion 4 (client part, core): the external tool's ``reads`` edge, point mcp_client."""
    w = await _published({"mcp_client": "enforce"})
    client = McpClientGuard(w.guard("mcp_client"))
    decision = await client.check(SCOPE_A, SERVER, "lookup")
    assert (decision.effect, decision.rule_ids) == ("deny", (RULE,))
    (record,) = w.recorder.records
    assert (record.point, record.subject.mcp_server_id) == ("mcp_client", EXTERNAL.mcp_server_id)
    with pytest.raises(ValueError, match="mcp_client"):
        McpClientGuard(w.guard("tool_call"))


async def test_a_targeted_binding_applies_only_to_its_target() -> None:
    """Criterion 5: target set to one tool; the null-target binding is off."""
    w = await _published(
        extra_tools=[OTHER_ID],
    )
    await set_mode(w.engine, PID, "tool_call", "off")
    stored = await w.engine.policies.get("acme", PID)
    assert stored is not None
    (targeted,) = await w.engine.bindings.ensure_bindings(
        stored.policy,
        ["tool_call"],
        "audit",
        updated_by=WORKER_ID,
        target=TargetRef(canonical_id=TOOL_ID, entity_type="tool"),
    )
    await _set_binding(w, targeted.binding.binding_id.root, "enforce")
    guard = w.guard()
    assert (await guard.before_invoke(TOOL, SCOPE_A)).effect == "deny"
    other = await guard.before_invoke(OTHER, SCOPE_A)
    assert (other.effect, other.reason) == ("allow", "no_binding")


async def test_a_null_target_binding_applies_to_every_tool_of_the_point() -> None:
    w = await _published({"tool_call": "enforce"}, extra_tools=[OTHER_ID])
    guard = w.guard()
    assert (await guard.before_invoke(TOOL, SCOPE_A)).effect == "deny"
    assert (await guard.before_invoke(OTHER, SCOPE_A)).effect == "deny"


async def test_customer_wide_policy_applies_in_every_domain_the_scope_holds() -> None:
    w = await guard_world()
    await publish(w.engine, "data_sensitivity_access", domain=CONTROL)
    await set_mode(w.engine, PID, "tool_call", "enforce")
    assert (await w.guard().before_invoke(TOOL, SCOPE_A)).effect == "deny"
    # A scope that holds only the customer-control domain is not "wide": no relevant binding.
    control_only = scope_for([CONTROL], hex_char="c")
    decision = await w.guard().before_invoke(TOOL, control_only)
    assert (decision.effect, decision.reason) == ("allow", "no_binding")


async def test_an_active_exception_turns_enforce_into_allow() -> None:
    """Criterion 6: an approved exception for (policy, rule, tool) -> allow with its id."""
    w = await _published({"tool_call": "enforce"})
    exception_id = await approve_exception(w.engine, policy_id=PID, rule_id=RULE, subject=TOOL_ID)
    decision = await w.guard().before_invoke(TOOL, SCOPE_A)
    assert (decision.effect, decision.reason) == ("allow", "exception_applied")
    assert decision.exception_ids == (exception_id,)
    assert w.recorder.records == []  # allows are counted, not recorded


async def test_a_scope_outside_the_policy_domain_is_never_decided() -> None:
    """Criterion 8: the decision uses the derived scope only and names nothing outside it."""
    w = await _published({"tool_call": "enforce"})
    other_domain = scope_for(["commercial:acme:catalog:domain:b"], hex_char="b")
    decision = await w.guard().before_invoke(TOOL, other_domain)
    assert (decision.effect, decision.policy_ids, decision.rule_ids) == ("allow", (), ())
    assert w.recorder.records == []


async def test_a_fresh_snapshot_makes_no_store_or_catalog_call() -> None:
    """Criterion 9: with the bindings, snapshot and entity cache warm, a decision does no I/O."""
    w = await _published({"tool_call": "enforce"})
    guard = w.guard()
    assert (await guard.before_invoke(TOOL, SCOPE_A)).effect == "deny"
    w.reset_calls()
    w.clock.seconds = 30  # inside the 60 s lifetime
    assert (await guard.before_invoke(TOOL, SCOPE_A)).effect == "deny"
    assert w.store_calls() == []
    assert w.catalog.calls == []


async def test_a_mode_change_is_seen_after_one_lifetime_without_restart() -> None:
    """Every call is decided at invoke time; a binding moved to enforce applies on refresh."""
    w = await _published()
    guard = w.guard()
    assert (await guard.before_invoke(TOOL, SCOPE_A)).effect == "audit"
    await set_mode(w.engine, PID, "tool_call", "enforce")
    w.clock.seconds = 62  # past the 60 s lifetime: bindings and snapshot refresh
    assert (await guard.before_invoke(TOOL, SCOPE_A)).effect == "deny"


def test_subject_ids_follow_clarification_4() -> None:
    subject = builtin_tool_subject("commercial", "acme", "Search Catalog!")
    assert subject.tool_id == "commercial:acme:neurosphere:tool:search-catalog-"
    assert EXTERNAL.mcp_server_id == f"commercial:acme:neurosphere:mcp_server:{SERVER}"
    assert EXTERNAL.tool_id == f"commercial:acme:neurosphere:tool:{SERVER}/lookup"
    assert DOMAIN_A.startswith("commercial:acme:")
