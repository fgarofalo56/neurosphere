"""Guard options and the decision value the checks return (PRP-114)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Final, Literal

__all__ = [
    "ENV_FAILURE_MODE",
    "FAILURE_MODES",
    "MAX_TIMEOUT_MS",
    "GuardDecision",
    "GuardDenied",
    "GuardMatch",
    "GuardOptions",
    "require_allowed",
]

ENV_FAILURE_MODE: Final = "NS_AGENT_GUARD_FAILURE_MODE"
FAILURE_MODES: Final = ("fail_open", "fail_closed")
MAX_TIMEOUT_MS: Final = 2000
MAX_CACHE_SIZE: Final = 100_000

FailureMode = Literal["fail_open", "fail_closed"]
Effect = Literal["allow", "deny", "audit"]


@dataclass(frozen=True, slots=True)
class GuardOptions:
    """How the guard asks and what it answers when it cannot ask.

    ``failure_mode``: ``fail_open`` (the default: answer ``allow`` with ``fail_open=True``) or
    ``fail_closed`` (answer ``deny`` with reason ``guard_unavailable``). Left as ``None`` it comes
    from ``NS_AGENT_GUARD_FAILURE_MODE``, then from the server's ``X-NS-Guard-Failure-Mode``
    header, then ``fail_open``. ``timeout_ms`` is per call (1..2000, default 300).
    ``cache_size`` bounds the answers kept (each for the server's ``cache_ttl_seconds``).
    ``agent_id`` is the catalog agent the checks ask about; it falls back to ``ns.init``'s
    ``agent_id`` and then ``NS_AGENT_ID``.
    """

    failure_mode: FailureMode | None = None
    timeout_ms: int = 300
    cache_size: int = 1024
    agent_id: str | None = None

    def __post_init__(self) -> None:
        if self.failure_mode is not None and self.failure_mode not in FAILURE_MODES:
            raise ValueError("failure_mode must be fail_open or fail_closed")
        object.__setattr__(self, "timeout_ms", min(max(int(self.timeout_ms), 1), MAX_TIMEOUT_MS))
        object.__setattr__(self, "cache_size", min(max(int(self.cache_size), 0), MAX_CACHE_SIZE))

    def configured_failure_mode(self) -> FailureMode | None:
        """The app's choice: the option, else a valid ``NS_AGENT_GUARD_FAILURE_MODE``."""
        if self.failure_mode is not None:
            return self.failure_mode
        raw = os.environ.get(ENV_FAILURE_MODE, "").strip().lower()
        if raw == "fail_open":
            return "fail_open"
        if raw == "fail_closed":
            return "fail_closed"
        return None


@dataclass(frozen=True, slots=True)
class GuardMatch:
    """One matching rule: ids only (the server never sends rule parameters)."""

    policy_id: str
    policy_version: int
    rule_id: str
    rule_kind: str
    effect: str


@dataclass(frozen=True, slots=True)
class GuardDecision:
    """The guard's answer. Advisory: the guard is cooperative, and an agent that does not ask
    is not constrained by it.

    ``degraded`` is true when the answer did not come from a full server decision (the server
    said so, or the guard could not ask). ``fail_open`` is true when the guard could not ask and
    answered ``allow`` because of its failure mode. ``reasons`` are reason codes, never text.
    """

    effect: Effect
    matches: tuple[GuardMatch, ...] = ()
    degraded: bool = False
    fail_open: bool = False
    advisory: bool = True
    reasons: tuple[str, ...] = ()
    cache_ttl_seconds: int = 0
    cached: bool = field(default=False, compare=False)

    @property
    def allowed(self) -> bool:
        """False only for ``deny``; ``audit`` means "allowed, and it would have matched"."""
        return self.effect != "deny"


class GuardDenied(Exception):  # noqa: N818 - public name fixed by PRP-114
    """Raised only by :func:`require_allowed` for a ``deny`` answer. Carries the decision; its
    message names reason codes and rule ids only."""

    def __init__(self, decision: GuardDecision) -> None:
        rules = ",".join(m.rule_id for m in decision.matches) or "none"
        reasons = ",".join(decision.reasons) or "none"
        super().__init__(f"guard answered deny (rules={rules} reasons={reasons})")
        self.decision = decision


def require_allowed(decision: GuardDecision) -> GuardDecision:
    """Return ``decision``, or raise :class:`GuardDenied` when its effect is ``deny``.

    The one way the guard raises into the agent, and only when the app calls it."""
    if decision.effect == "deny":
        raise GuardDenied(decision)
    return decision
