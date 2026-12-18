"""PRP-113 item 7: tool arguments never leave the registry; scope cannot be widened.

Real PRP-105 engine (in-memory stores), the real :class:`PolicyToolGuard` writing
``govpolicy.decide`` through :class:`AuditToolGuardRecorder` into the engine's audit chain, and a
``ToolRegistry`` with an observer and a refusal sink. For each outcome (allow, would-deny under
``audit``, deny under ``enforce``) a planted argument value must appear nowhere: not in the audit
chain, a log record, the counters, the observer's events, the refusal events or the error body.

Scope: the decision uses only the server-derived scope. An argument naming a domain, customer or
policy is refused before the guard is asked (the registry's scope-shaped-key refusal runs
first), and the decision for a caller outside the policy's domain names no id from that domain.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import Any

import pytest

_CORE_TESTS = Path(__file__).resolve().parents[3] / "packages" / "core" / "tests"
if str(_CORE_TESTS) not in sys.path:
    sys.path.insert(0, str(_CORE_TESTS))

from governance_enforcement_tools.tool_guard_support import (  # noqa: E402  # pyright: ignore[reportMissingImports]
    SCOPE_A,
    TOOL,
    HandlerSpy,
    Observer,
    Sink,
    guard_world,
    publish,
    scope_for,
    set_mode,
    spec,
)
from neurosphere_core.copilot.tools.errors import ToolPolicyDeniedError  # noqa: E402
from neurosphere_core.copilot.tools.registry import ToolRegistry  # noqa: E402
from neurosphere_core.errors import NeuroSphereError  # noqa: E402
from neurosphere_core.governance.enforcement.tools import (  # noqa: E402
    AuditToolGuardRecorder,
    PolicyToolGuard,
)

SECRET = "zq-" + "plant" * 3 + "-7731"
PID = "data-sensitivity-access"


async def _setup(mode: str | None) -> tuple[Any, PolicyToolGuard, HandlerSpy, Observer, Sink]:
    w = await guard_world()
    if mode is not None:
        await publish(w.engine, "data_sensitivity_access")
        if mode == "enforce":
            await set_mode(w.engine, PID, "tool_call", "enforce")
    guard = PolicyToolGuard(
        w.decider,
        w.bindings,
        point="tool_call",
        catalog=w.catalog,
        recorder=AuditToolGuardRecorder(w.engine.audit),
        counters=w.counters,
        clock=w.clock,
    )
    handler, observer, sink = HandlerSpy(), Observer(), Sink()
    return w, guard, handler, observer, sink


async def _everything(w: Any, observer: Observer, sink: Sink, logs: str, error: str) -> str:
    chains = []
    for record in await w.engine.audit.read_range(_chain(), start=0, limit=500):
        chains.append(record.model_dump_json())
    return "\n".join(
        [
            *chains,
            logs,
            error,
            repr(w.counters.snapshot()),
            repr(list(w.counters.recent)),
            repr(observer.events),
            repr(sink.events),
        ]
    )


def _chain() -> str:
    from neurosphere_core.governance.policy import governance_policy_chain_id

    return governance_policy_chain_id("acme")


@pytest.mark.parametrize(
    ("mode", "effect"), [(None, "allow"), ("audit", "audit"), ("enforce", "deny")]
)
async def test_arguments_never_reach_audit_logs_metrics_or_errors(
    mode: str | None, effect: str, caplog: pytest.LogCaptureFixture
) -> None:
    w, guard, handler, observer, sink = await _setup(mode)
    registry = ToolRegistry([spec(handler)], sink=sink, observer=observer, decision_hook=guard)
    caplog.set_level(logging.DEBUG)
    error = ""
    try:
        await registry.invoke(TOOL, {"text": SECRET}, SCOPE_A)
    except NeuroSphereError as exc:
        error = f"{exc!s} {exc!r} {getattr(exc, 'detail', '')}"
    assert handler.calls == (0 if effect == "deny" else 1)
    decisions = [e.decision_effect for e in observer.events]
    if effect == "deny":
        assert "denied by governance policy" in error, error
    else:
        assert decisions == [effect]
    if mode is not None:
        operations = [
            r.operation for r in await w.engine.audit.read_range(_chain(), start=0, limit=500)
        ]
        assert "govpolicy.decide" in operations  # the record exists, so the check is not vacuous
    text = await _everything(w, observer, sink, caplog.text, error)
    assert SECRET not in text


async def test_a_deny_error_carries_policy_and_rule_ids_only() -> None:
    w, guard, handler, observer, sink = await _setup("enforce")
    registry = ToolRegistry([spec(handler)], sink=sink, observer=observer, decision_hook=guard)
    with pytest.raises(ToolPolicyDeniedError) as caught:
        await registry.invoke(TOOL, {"text": SECRET}, SCOPE_A)
    assert caught.value.reason == "policy_denied"
    assert caught.value.policy_ids == (PID,)
    assert caught.value.rule_ids == ("r-data-sensitivity-access",)
    assert SECRET not in str(caught.value)
    assert "acme" not in str(caught.value)  # no subject, domain or customer in the detail
    del w


@pytest.mark.parametrize("key", ["domain_id", "customer_id", "scope", "tenant_id"])
async def test_a_scope_shaped_argument_is_refused_before_the_guard(key: str) -> None:
    w, guard, handler, _observer, sink = await _setup("enforce")
    asked: list[str] = []

    class Spying:
        async def before_invoke(self, spec_name: str, scope: Any) -> Any:
            asked.append(spec_name)
            return await guard.before_invoke(spec_name, scope)

    registry = ToolRegistry([spec(handler)], sink=sink, decision_hook=Spying())
    with pytest.raises(NeuroSphereError) as caught:
        await registry.invoke(TOOL, {"text": "x", key: "commercial:acme:catalog:domain:b"}, SCOPE_A)
    assert not isinstance(caught.value, ToolPolicyDeniedError)
    assert asked == [] and handler.calls == 0
    del w


async def test_a_policy_argument_cannot_skip_the_check() -> None:
    """``policy_id`` or ``mode`` in the arguments is an undeclared key: refused, never consulted."""
    w, guard, handler, _observer, sink = await _setup("enforce")
    registry = ToolRegistry([spec(handler)], sink=sink, decision_hook=guard)
    for extra in ({"policy_id": PID}, {"mode": "off"}, {"exception_id": "e-1"}):
        with pytest.raises(NeuroSphereError):
            await registry.invoke(TOOL, {"text": "x", **extra}, SCOPE_A)
    with pytest.raises(ToolPolicyDeniedError):
        await registry.invoke(TOOL, {"text": "x"}, SCOPE_A)
    assert handler.calls == 0
    del w


async def test_a_decision_outside_the_scope_names_no_foreign_id() -> None:
    w, guard, handler, observer, sink = await _setup("enforce")
    outside = scope_for(["commercial:acme:catalog:domain:b"], hex_char="b")
    registry = ToolRegistry([spec(handler)], sink=sink, observer=observer, decision_hook=guard)
    await registry.invoke(TOOL, {"text": "x"}, outside)
    assert handler.calls == 1
    (event,) = observer.events
    assert (event.decision_effect, event.rule_ids) == ("allow", ())
    assert all(not e.domain_ids for e in w.counters.recent)  # no domain of the policy named
