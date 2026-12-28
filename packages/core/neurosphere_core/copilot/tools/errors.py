"""Typed refusals of the copilot tool registry, all members of the PRP-01 error taxonomy.

Details never carry argument values: a refused model argument may hold anything, including
injected instructions, so only names and fixed reasons reach an error body or a log line.
"""

from __future__ import annotations

from neurosphere_core.errors import (
    DependencyTransientError,
    ForbiddenError,
    InvalidSchemaError,
)

__all__ = [
    "ArgumentNotAllowedError",
    "ScopeArgumentRefusedError",
    "ToolBudgetError",
    "ToolNotRegisteredError",
    "ToolPermissionError",
    "ToolPolicyDeniedError",
    "ToolTimeoutError",
]


class ToolNotRegisteredError(ForbiddenError):
    """The model named a tool that is not on the allowlist. Nothing is looked up or invoked."""

    def __init__(self) -> None:
        super().__init__("tool is not registered", reason="tool_not_registered")


class ScopeArgumentRefusedError(ForbiddenError):
    """A scope-shaped argument was supplied. The value is never consulted; the call is refused."""

    def __init__(self) -> None:
        super().__init__(
            "scope is derived by the server and cannot be supplied", reason="scope_argument_refused"
        )


class ArgumentNotAllowedError(ForbiddenError):
    """The call carried an argument the tool does not declare.

    ``misplaced`` is true only when every undeclared name is a real field of one of the tool's
    own nested arguments, sent one level too high. An invented name is never "misplaced": that is
    how a poisoned tool description asks for data to be smuggled out. ``allowed`` holds the names
    the tool declares (server-side constants).
    """

    def __init__(self, *, allowed: tuple[str, ...] = (), misplaced: bool = False) -> None:
        self.allowed = allowed
        self.misplaced = misplaced
        super().__init__("argument is not allowed for this tool", reason="argument_not_allowed")


class ToolPermissionError(ForbiddenError):
    """The derived scope lacks the permission the tool needs on any domain."""

    def __init__(self, permission: str) -> None:
        super().__init__(f"{permission} is not held on any domain", reason="permission_denied")


#: Most policy or rule ids one denial names (the detail stays short and bounded).
_MAX_DENIAL_IDS = 10


class ToolPolicyDeniedError(ForbiddenError):
    """A governance policy refused the call before the handler ran (PRP-113).

    ``reason`` is ``policy_denied`` (an ``enforce`` binding matched) or ``policy_unavailable``
    (an ``enforce`` binding applies but the decision could not be made: fail closed). The detail
    names the policy and rule ids only; never a tool argument, a subject or a domain.
    """

    def __init__(
        self,
        *,
        reason: str = "policy_denied",
        policy_ids: tuple[str, ...] = (),
        rule_ids: tuple[str, ...] = (),
    ) -> None:
        self.policy_ids = tuple(policy_ids[:_MAX_DENIAL_IDS])
        self.rule_ids = tuple(rule_ids[:_MAX_DENIAL_IDS])
        if reason == "policy_unavailable":
            detail = "the governance policy decision is unavailable"
        else:
            detail = "denied by governance policy"
            if self.policy_ids:
                detail += "; policies: " + ",".join(self.policy_ids)
            if self.rule_ids:
                detail += "; rules: " + ",".join(self.rule_ids)
        super().__init__(detail, reason=reason)


class ToolBudgetError(InvalidSchemaError):
    """The structured query asks for something the tool budget or operation set does not allow."""

    def __init__(self, detail: str, *, reason: str = "budget_denied") -> None:
        super().__init__(detail, reason=reason)


class ToolTimeoutError(DependencyTransientError):
    """The tool exceeded its wall-clock budget."""

    def __init__(self) -> None:
        super().__init__("tool exceeded its time budget", reason="tool_timeout")
