"""``ToolRegistry`` pre-invoke decision hook (PRP-113 item 1; criteria 1, 3 and 9 at the registry).

The hook runs after the registration, scope-shaped-key, undeclared-key and schema checks and
before the handler; it gets the tool NAME and the derived scope, never the arguments; it is asked
on every invoke; a ``deny`` (or a failing hook) never reaches the handler.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

import pytest
from neurosphere_core.copilot.tools.errors import (
    ArgumentNotAllowedError,
    ScopeArgumentRefusedError,
    ToolNotRegisteredError,
    ToolPolicyDeniedError,
)
from neurosphere_core.copilot.tools.registry import ToolDecision, ToolRegistry
from neurosphere_core.errors import ForbiddenError, InvalidSchemaError
from neurosphere_core.scope import IdentityScope

from .tool_guard_support import SCOPE_A, TOOL, HandlerSpy, Observer, Sink, spec

SECRET = "pw-" + "q7" * 6 + "-arg-value"


@dataclass
class Hook:
    answers: list[ToolDecision]
    seen: list[tuple[str, str]] = field(default_factory=list[tuple[str, str]])
    fail: bool = False

    async def before_invoke(self, spec_name: str, scope: IdentityScope) -> ToolDecision:
        self.seen.append((spec_name, scope.scope_hash))
        if self.fail:
            raise ConnectionError("policy store down")
        return self.answers[min(len(self.seen), len(self.answers)) - 1]


ALLOW = ToolDecision(effect="allow", reason="no_binding")
AUDIT = ToolDecision(effect="audit", reason="policy_audit", policy_ids=("p1",), rule_ids=("r1",))
DENY = ToolDecision(effect="deny", reason="policy_denied", policy_ids=("p1",), rule_ids=("r1",))


async def test_without_a_hook_the_registry_behaves_as_before() -> None:
    handler, observer = HandlerSpy(), Observer()
    registry = ToolRegistry([spec(handler)], observer=observer)
    result = await registry.invoke(TOOL, {"text": SECRET}, SCOPE_A)
    assert result.tool == TOOL and handler.calls == 1
    assert registry.guarded is False and registry.point == "tool_call"
    (event,) = observer.events
    assert (event.outcome, event.decision_effect, event.rule_ids) == ("allowed", None, ())


@pytest.mark.parametrize("answer", [ALLOW, AUDIT])
async def test_allow_and_audit_run_the_handler_unchanged(answer: ToolDecision) -> None:
    handler, observer, hook = HandlerSpy(), Observer(), Hook([answer])
    registry = ToolRegistry([spec(handler)], observer=observer, decision_hook=hook)
    result = await registry.invoke(TOOL, {"text": SECRET}, SCOPE_A)
    assert handler.calls == 1 and result.tool == TOOL
    assert hook.seen == [(TOOL, SCOPE_A.scope_hash)]  # the name and the scope, nothing else
    (event,) = observer.events
    assert event.decision_effect == answer.effect
    assert event.rule_ids == answer.rule_ids


async def test_deny_never_calls_the_handler(caplog: pytest.LogCaptureFixture) -> None:
    handler, observer, sink, hook = HandlerSpy(), Observer(), Sink(), Hook([DENY])
    registry = ToolRegistry([spec(handler)], observer=observer, sink=sink, decision_hook=hook)
    caplog.set_level(logging.DEBUG)
    with pytest.raises(ToolPolicyDeniedError) as raised:
        await registry.invoke(TOOL, {"text": SECRET}, SCOPE_A)
    assert handler.calls == 0
    assert isinstance(raised.value, ForbiddenError)
    assert raised.value.reason == "policy_denied"
    assert (raised.value.policy_ids, raised.value.rule_ids) == (("p1",), ("r1",))
    (event,) = observer.events
    assert (event.outcome, event.reason, event.decision_effect) == (
        "refused",
        "policy_denied",
        "deny",
    )
    assert [(e.tool, e.reason, e.key_names) for e in sink.events] == [(TOOL, "policy_denied", ())]
    assert SECRET not in caplog.text
    assert SECRET not in str(raised.value) and SECRET not in repr(observer.events)


async def test_a_failing_hook_fails_closed_without_raising_anything_else() -> None:
    handler, hook = HandlerSpy(), Hook([ALLOW], fail=True)
    registry = ToolRegistry([spec(handler)], decision_hook=hook)
    with pytest.raises(ToolPolicyDeniedError) as raised:
        await registry.invoke(TOOL, {"text": SECRET}, SCOPE_A)
    assert raised.value.reason == "policy_unavailable" and handler.calls == 0


async def test_the_hook_is_asked_on_every_invoke_never_cached() -> None:
    """A state change between two calls (allow, then an enforce deny) takes effect at once."""
    handler, hook = HandlerSpy(), Hook([ALLOW, DENY, ALLOW])
    registry = ToolRegistry([spec(handler)], decision_hook=hook)
    await registry.invoke(TOOL, {}, SCOPE_A)
    with pytest.raises(ToolPolicyDeniedError):
        await registry.invoke(TOOL, {}, SCOPE_A)
    await registry.invoke(TOOL, {}, SCOPE_A)
    assert len(hook.seen) == 3 and handler.calls == 2


@pytest.mark.parametrize(
    ("name", "args", "error"),
    [
        ("not_a_tool", {}, ToolNotRegisteredError),
        (TOOL, {"domain_id": "commercial:acme:catalog:domain:other"}, ScopeArgumentRefusedError),
        (TOOL, {"policy": "p1"}, ArgumentNotAllowedError),
        (TOOL, {"text": 7}, InvalidSchemaError),
    ],
)
async def test_earlier_refusals_run_before_the_decision(
    name: str, args: dict[str, object], error: type[Exception]
) -> None:
    """Order: registration, scope-shaped keys, undeclared keys, schema, THEN the decision."""
    handler, hook = HandlerSpy(), Hook([DENY])
    registry = ToolRegistry([spec(handler)], decision_hook=hook)
    with pytest.raises(error):
        await registry.invoke(name, args, SCOPE_A)
    assert hook.seen == [] and handler.calls == 0


async def test_with_decision_hook_keeps_the_specs_and_sets_the_point() -> None:
    handler, hook = HandlerSpy(), Hook([DENY])
    base = ToolRegistry([spec(handler)])
    guarded = base.with_decision_hook(hook, point="mcp_server")
    assert guarded.names == base.names and guarded.point == "mcp_server" and guarded.guarded
    await base.invoke(TOOL, {}, SCOPE_A)  # the original stays unguarded
    with pytest.raises(ToolPolicyDeniedError):
        await guarded.invoke(TOOL, {}, SCOPE_A)
    assert handler.calls == 1
