"""Criterion 7 (GD-22): an unavailable decision fails closed under ``enforce`` and open (counted
``tool_guard_degraded``) under ``audit``; no failure ever raises out of the guard."""

from __future__ import annotations

from typing import Any

import pytest
from neurosphere_core.governance.policy import PolicyDecider

from .tool_guard_support import SCOPE_A, TOOL, GuardWorld, guard_world, publish, set_mode

PID = "data-sensitivity-access"


async def _warm(mode: str) -> GuardWorld:
    """Published, decided once at t=1 s (bindings, snapshot and caches loaded)."""
    w = await guard_world()
    await publish(w.engine, "data_sensitivity_access")
    if mode != "audit":
        await set_mode(w.engine, PID, "tool_call", mode)
    await w.guard().before_invoke(TOOL, SCOPE_A)
    return w


def _break_stores(w: GuardWorld) -> None:
    for spy in (w.policies, w.bindings, w.exceptions):
        spy.fail = True


@pytest.mark.parametrize(("mode", "effect"), [("enforce", "deny"), ("audit", "allow")])
async def test_stale_snapshot_beyond_the_lifetime(mode: str, effect: str) -> None:
    """Stores down after one lifetime: the decider answers ``stale_snapshot`` -> unavailable."""
    w = await _warm(mode)
    guard = w.guard()
    w.counters.degraded = 0
    w.recorder.records.clear()
    await guard.before_invoke(TOOL, SCOPE_A)  # fresh answer at t=1 s on this guard
    _break_stores(w)
    w.clock.seconds = 70  # past 60 s: refresh fails, snapshot older than allowed
    decision = await guard.before_invoke(TOOL, SCOPE_A)
    assert decision.effect == effect and decision.degraded
    assert w.counters.degraded == 1
    if mode == "enforce":
        assert decision.reason == "policy_unavailable"
        assert [(r.effect, r.reason) for r in w.recorder.records][-1] == (
            "deny",
            "policy_unavailable",
        )
    else:
        assert decision.reason == "tool_guard_degraded"


async def test_bindings_older_than_twice_the_lifetime_with_enforce_deny() -> None:
    w = await _warm("enforce")
    _break_stores(w)
    w.clock.seconds = 200  # 2 x 60 s passed since the bindings were loaded
    decision = await w.guard().before_invoke(TOOL, SCOPE_A)
    assert (decision.effect, decision.reason) == ("deny", "policy_unavailable")


async def test_a_binding_store_that_never_answered_fails_closed() -> None:
    """No binding list was ever loaded: which bindings exist is unknown, so deny."""
    w = await guard_world()
    w.bindings.fail = True
    decision = await w.guard().before_invoke(TOOL, SCOPE_A)
    assert (decision.effect, decision.reason) == ("deny", "policy_unavailable")
    assert w.counters.degraded == 1


@pytest.mark.parametrize(("mode", "effect"), [("enforce", "deny"), ("audit", "allow")])
async def test_a_raising_decider_never_raises_out(
    mode: str, effect: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = await _warm(mode)

    async def boom(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError("decider down")

    monkeypatch.setattr(PolicyDecider, "decide_detail", boom)
    decision = await w.guard().before_invoke(TOOL, SCOPE_A)
    assert decision.effect == effect and decision.degraded


async def test_snapshot_unavailable_is_unavailable() -> None:
    """A decider that never loaded a snapshot (``snapshot_unavailable``) under enforce: deny."""
    w = await guard_world()
    await publish(w.engine, "data_sensitivity_access")
    await set_mode(w.engine, PID, "tool_call", "enforce")
    guard = w.guard()
    await guard.before_invoke(TOOL, SCOPE_A)  # loads the bindings
    w.policies.fail = True
    # A new decider over a failing policy store has no snapshot at all.
    other = PolicyDecider(
        w.policies,  # type: ignore[arg-type]
        w.engine.bindings,
        w.exceptions,  # type: ignore[arg-type]
        settings=w.settings,
    )
    guard._decider = other  # pyright: ignore[reportPrivateUsage]
    decision = await guard.before_invoke(TOOL, SCOPE_A)
    assert (decision.effect, decision.reason) == ("deny", "policy_unavailable")


async def test_an_unexpected_error_inside_the_guard_is_a_closed_deny(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    w = await _warm("audit")
    guard = w.guard()

    def broken() -> int:
        raise RuntimeError("settings provider broke")

    monkeypatch.setattr(w.decider, "ttl_seconds", broken)
    decision = await guard.before_invoke(TOOL, SCOPE_A)
    assert (decision.effect, decision.reason) == ("deny", "policy_unavailable")
