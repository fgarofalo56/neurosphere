"""The allowlisted copilot tool registry and its single entry point, ``ToolRegistry.invoke``.

``invoke(name, raw_args, scope)`` is the only way a model-chosen call reaches a tool:

1. Only registered tool names resolve; anything else is ``ToolNotRegisteredError``.
2. Any top-level key shaped like a scope (``SCOPE_SHAPED_KEYS``) is logged by NAME and the call
   is refused. The value is never read: "ignored" is implemented as never used, logged, refused.
3. Any other key the tool does not declare is refused too.
4. Remaining arguments are validated against the tool's Pydantic model (extra keys forbidden).
5. The optional pre-invoke decision hook (PRP-113, :class:`ToolDecisionHook`) is asked, at
   invoke time and for every call, with the tool NAME and the server-derived scope only. A
   ``deny`` refuses the call (``ToolPolicyDeniedError``) before the handler runs; a hook that
   raises is a ``deny`` with reason ``policy_unavailable`` (fail closed). The hook never sees
   the arguments.
6. The tool runs under a clamped wall-clock budget with the server-derived scope.

Logs and sink events carry key names only (bounded), never argument values or prompt text.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Final, Literal, Protocol, get_args

from pydantic import BaseModel, ValidationError

from neurosphere_core.auth.scope import Permission, domains_with_permission
from neurosphere_core.copilot.tools.args import ToolArgs
from neurosphere_core.copilot.tools.errors import (
    ArgumentNotAllowedError,
    ScopeArgumentRefusedError,
    ToolNotRegisteredError,
    ToolPolicyDeniedError,
    ToolTimeoutError,
)
from neurosphere_core.copilot.tools.models import ToolResult
from neurosphere_core.errors import ForbiddenError, InvalidSchemaError, ValidationIssue
from neurosphere_core.scope import IdentityScope

__all__ = [
    "DEFAULT_TIMEOUT_MS",
    "MAX_TIMEOUT_MS",
    "SCOPE_SHAPED_KEYS",
    "RefusalEvent",
    "RefusalSink",
    "ToolCallEvent",
    "ToolCallObserver",
    "ToolDecision",
    "ToolDecisionHook",
    "ToolHandler",
    "ToolPoint",
    "ToolRegistry",
    "ToolSpec",
]

logger = logging.getLogger("neurosphere.copilot.tools")

#: Normalized (lowercase, ``-``/``_``/space removed) names that look like authorization scope.
#: A model must never supply these; the server derives them.
SCOPE_SHAPED_KEYS: Final = frozenset(
    {
        "domainid",
        "domainids",
        "domain",
        "domains",
        "customerid",
        "customer",
        "tenantid",
        "tenant",
        "alloweddomains",
        "allowedresources",
        "scope",
        "scopehash",
        "identityscope",
        "principalid",
        "principal",
        "roles",
        "role",
        "permissions",
        "cloud",
        "policyversion",
        "subscriptionid",
        "workspaceid",
    }
)

DEFAULT_TIMEOUT_MS: Final = 5_000
MAX_TIMEOUT_MS: Final = 10_000
_MAX_LOGGED_KEYS: Final = 8
_MAX_KEY_LENGTH: Final = 64
_SAFE_KEY: Final = re.compile(r"^[A-Za-z0-9_.-]+$")

ToolHandler = Callable[[IdentityScope, Any], Awaitable[ToolResult]]


@dataclass(frozen=True)
class ToolSpec:
    """One registered tool. ``permission`` is documentation for the manifest; the handler
    rechecks it against the derived scope itself."""

    name: str
    description: str
    args_model: type[ToolArgs]
    permission: Permission
    handler: ToolHandler


@dataclass(frozen=True)
class RefusalEvent:
    """What the audit sink sees for a refused call: names and reasons only, never values."""

    tool: str
    reason: str
    key_names: tuple[str, ...]
    scope_hash: str


class RefusalSink(Protocol):
    def refused(self, event: RefusalEvent) -> None: ...


@dataclass(frozen=True)
class ToolCallEvent:
    """One tool invocation as the audit observer sees it (PRP-78).

    Carries the tool name, the outcome, a fixed reason code, the domain ids consulted, the number
    of records returned and the scope hash. Never an argument value, prompt text or returned row.
    """

    tool: str
    outcome: Literal["allowed", "refused", "failed"]
    reason: str | None
    domain_ids: tuple[str, ...]
    record_count: int
    scope_hash: str
    #: PRP-113: the pre-invoke decision (``None`` when no hook ran: no hook, or refused earlier).
    decision_effect: Literal["allow", "audit", "deny"] | None = None
    #: PRP-113: rule ids of the matches behind a ``deny`` or audit-mode would-deny.
    rule_ids: tuple[str, ...] = ()


class ToolCallObserver(Protocol):
    """Told once per ``invoke``, whatever the outcome. It can never change that outcome."""

    async def tool_called(self, event: ToolCallEvent) -> None: ...


ToolPoint = Literal["tool_call", "mcp_server"]


@dataclass(frozen=True)
class ToolDecision:
    """What a :class:`ToolDecisionHook` answered for one call (PRP-113).

    ``effect``: ``allow`` (run), ``audit`` (run; an audit-mode binding would have denied) or
    ``deny`` (refuse before the handler). ``reason`` is a fixed code (``policy_denied``,
    ``policy_unavailable``, ``no_binding``...). Ids only: policy, rule and exception ids.
    """

    effect: Literal["allow", "audit", "deny"]
    reason: str | None = None
    policy_ids: tuple[str, ...] = ()
    rule_ids: tuple[str, ...] = ()
    exception_ids: tuple[str, ...] = ()
    degraded: bool = False


class ToolDecisionHook(Protocol):
    """Asked once per call, after argument validation and before the handler.

    Receives the registered tool NAME and the server-derived scope, never the arguments, so a
    model-supplied value can neither reach the decision nor widen it.
    """

    async def before_invoke(self, spec_name: str, scope: IdentityScope) -> ToolDecision: ...


def _event_now() -> datetime:
    return datetime.now(UTC)


def _normalize(key: str) -> str:
    return re.sub(r"[-_\s]", "", key).lower()


def _nested_field_names(args_model: type[ToolArgs]) -> frozenset[str]:
    """Field names of the models a tool nests directly under its own arguments."""
    names: set[str] = set()
    for info in args_model.model_fields.values():
        for candidate in (info.annotation, *get_args(info.annotation)):
            if isinstance(candidate, type) and issubclass(candidate, BaseModel):
                names.update(candidate.model_fields)
    return frozenset(names)


def _safe_names(keys: list[str]) -> tuple[str, ...]:
    """Bounded, charset-restricted key names; anything odd is replaced, never echoed."""
    names = [k[:_MAX_KEY_LENGTH] if _SAFE_KEY.fullmatch(k) else "<unprintable>" for k in keys]
    return tuple(names[:_MAX_LOGGED_KEYS])


class ToolRegistry:
    """Holds the tools registered at construction. The set is immutable afterwards."""

    def __init__(
        self,
        specs: Sequence[ToolSpec],
        *,
        sink: RefusalSink | None = None,
        observer: ToolCallObserver | None = None,
        decision_hook: ToolDecisionHook | None = None,
        point: ToolPoint = "tool_call",
    ) -> None:
        names = [s.name for s in specs]
        if len(set(names)) != len(names):
            raise ValueError("duplicate tool name")
        self._specs: Mapping[str, ToolSpec] = {s.name: s for s in specs}
        known: set[str] = set()
        for spec in self._specs.values():
            known.update(spec.args_model.model_fields)
            known.update(_nested_field_names(spec.args_model))
        self._known_keys = frozenset(known)
        self._sink = sink
        self._observer = observer
        self._hook = decision_hook
        self._point: ToolPoint = point

    @property
    def names(self) -> tuple[str, ...]:
        return tuple(sorted(self._specs))

    @property
    def point(self) -> ToolPoint:
        """The enforcement point this registry's hook decides for (PRP-113)."""
        return self._point

    @property
    def guarded(self) -> bool:
        """True when a pre-invoke decision hook is attached."""
        return self._hook is not None

    def manifest(self) -> tuple[ToolSpec, ...]:
        """The registered specs, sorted by name (for the model's tool list)."""
        return tuple(self._specs[n] for n in self.names)

    def with_decision_hook(
        self, hook: ToolDecisionHook | None, *, point: ToolPoint = "tool_call"
    ) -> ToolRegistry:
        """The same specs, sink and observer with ``hook`` asked before every handler."""
        return ToolRegistry(
            self.manifest(),
            sink=self._sink,
            observer=self._observer,
            decision_hook=hook,
            point=point,
        )

    async def invoke(
        self, name: str, raw_args: Mapping[str, object], scope: IdentityScope
    ) -> ToolResult:
        spec = self._specs.get(name) if isinstance(name, str) else None
        decided: list[ToolDecision] = []
        try:
            result = await self._run(spec, raw_args, scope, decided)
        except (ForbiddenError, InvalidSchemaError) as exc:
            await self._observe(spec, "refused", exc.reason, (), 0, scope, decided)
            raise
        except ToolTimeoutError as exc:
            await self._observe(spec, "failed", exc.reason, (), 0, scope, decided)
            raise
        except Exception:
            await self._observe(spec, "failed", "tool_failed", (), 0, scope, decided)
            raise
        domains = result.domain_ids
        if not domains and spec is not None:
            domains = tuple(
                sorted(domains_with_permission(scope, spec.permission, now=_event_now()))
            )
        await self._observe(spec, "allowed", None, domains, len(result.records), scope, decided)
        return result

    async def _decide(
        self, spec: ToolSpec, scope: IdentityScope, decided: list[ToolDecision]
    ) -> None:
        """Ask the hook (no arguments reach it); refuse a ``deny``. Fail closed on an error."""
        if self._hook is None:
            return
        try:
            decision = await self._hook.before_invoke(spec.name, scope)
        except Exception as exc:
            logger.warning(
                "copilot tool decision failed",
                extra={"tool": spec.name, "point": self._point, "reason": type(exc).__name__},
            )
            decision = ToolDecision(effect="deny", reason="policy_unavailable", degraded=True)
        if not isinstance(decision, ToolDecision):  # pyright: ignore[reportUnnecessaryIsInstance]
            decision = ToolDecision(effect="deny", reason="policy_unavailable", degraded=True)
        decided.append(decision)
        if decision.effect == "deny":
            reason = decision.reason if decision.reason == "policy_unavailable" else "policy_denied"
            self._refuse(spec.name, reason, [], scope)
            raise ToolPolicyDeniedError(
                reason=reason, policy_ids=decision.policy_ids, rule_ids=decision.rule_ids
            )

    async def _run(
        self,
        spec: ToolSpec | None,
        raw_args: Mapping[str, object],
        scope: IdentityScope,
        decided: list[ToolDecision],
    ) -> ToolResult:
        if spec is None:
            self._refuse("<unregistered>", "tool_not_registered", [], scope)
            raise ToolNotRegisteredError

        keys = [str(k) for k in raw_args]
        scope_keys = [k for k in keys if _normalize(k) in SCOPE_SHAPED_KEYS]
        if scope_keys:
            self._refuse(spec.name, "scope_argument_refused", scope_keys, scope)
            raise ScopeArgumentRefusedError

        declared = set(spec.args_model.model_fields)
        extra = [k for k in keys if k not in declared]
        if extra:
            self._refuse(spec.name, "argument_not_allowed", extra, scope)
            raise ArgumentNotAllowedError(
                allowed=tuple(sorted(declared)),
                misplaced=set(extra) <= _nested_field_names(spec.args_model),
            )

        try:
            args = spec.args_model.model_validate(dict(raw_args))
        except ValidationError as exc:
            raise _invalid_schema(exc) from None

        # PRP-113: the policy decision, after validation and before the handler.
        await self._decide(spec, scope, decided)

        budget = args.requested_budget()
        timeout_ms = (
            DEFAULT_TIMEOUT_MS if budget is None else min(budget.timeout_ms, MAX_TIMEOUT_MS)
        )
        try:
            async with asyncio.timeout(timeout_ms / 1000):
                return await spec.handler(scope, args)
        except TimeoutError:
            raise ToolTimeoutError from None

    async def _observe(
        self,
        spec: ToolSpec | None,
        outcome: Literal["allowed", "refused", "failed"],
        reason: str | None,
        domain_ids: tuple[str, ...],
        record_count: int,
        scope: IdentityScope,
        decided: Sequence[ToolDecision] = (),
    ) -> None:
        """Tell the observer once. A failing observer is logged (no values) and ignored."""
        if self._observer is None:
            return
        decision = decided[-1] if decided else None
        event = ToolCallEvent(
            tool=spec.name if spec is not None else "<unregistered>",
            outcome=outcome,
            reason=reason,
            domain_ids=domain_ids,
            record_count=record_count,
            scope_hash=scope.scope_hash,
            decision_effect=decision.effect if decision is not None else None,
            rule_ids=decision.rule_ids if decision is not None else (),
        )
        try:
            await self._observer.tool_called(event)
        except Exception:
            logger.warning(
                "copilot tool observer failed",
                extra={"tool": event.tool, "outcome": event.outcome},
            )

    def _refuse(self, tool: str, reason: str, keys: list[str], scope: IdentityScope) -> None:
        names = _safe_names(keys)
        # In the message too: a plain log handler drops ``extra``, which left the hosted log
        # without the tool or the reason (issue 511). Only names this server knows are spelled
        # out there: an invented name is model text and could itself carry data.
        shown = [
            n if n in self._known_keys or _normalize(n) in SCOPE_SHAPED_KEYS else "<undeclared>"
            for n in names
        ]
        logger.warning(
            "copilot tool call refused: tool=%s reason=%s keys=%s",
            tool,
            reason,
            ",".join(shown) or "-",
            extra={
                "tool": tool,
                "reason": reason,
                "key_names": names,
                "scope_hash": scope.scope_hash,
            },
        )
        if self._sink is not None:
            self._sink.refused(
                RefusalEvent(tool=tool, reason=reason, key_names=names, scope_hash=scope.scope_hash)
            )


def _invalid_schema(exc: ValidationError) -> InvalidSchemaError:
    """Pointer + error type only: Pydantic messages can echo the offending value."""
    issues = [
        ValidationIssue("/" + "/".join(str(p) for p in e["loc"]), e["type"]) for e in exc.errors()
    ]
    return InvalidSchemaError(
        "tool arguments are invalid", errors=issues, reason="invalid_arguments"
    )
