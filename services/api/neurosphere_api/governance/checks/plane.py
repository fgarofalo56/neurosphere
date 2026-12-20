"""The registration check plane on ``app.state`` and its per-principal rate limiter (PRP-129).

``runtime/builders/governance_checks.py`` installs a :class:`GovCheckPlane` as
``app.state.governance_checks``. With ``NS_GOV_CHECK_ENABLED=false`` (or when the builder could
not build it) the attribute is ``None`` and the route answers 404 ``not_found`` as if it did not
exist, so a pipeline's Action exits 2 (could not decide), never 0.

The limiter is in memory and per replica (PRP-129 clarification 7): the effective limit is the
number of API replicas times ``NS_GOV_CHECK_RATE_PER_MINUTE``. Its key is the server-derived
principal id, never a header or anything in the body.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Final

from fastapi import FastAPI, Request
from neurosphere_core.errors import NotFoundError, RateLimitedError
from neurosphere_core.governance.checks import RegistrationChecker
from neurosphere_core.scope import IdentityScope

from neurosphere_api.ingest.limits import TokenBucketLimiter

__all__ = [
    "REASON_DISABLED",
    "REASON_RATE_LIMITED",
    "STATE_ATTRIBUTE",
    "GovCheckPlane",
    "GovCheckRateLimiter",
    "configure_governance_checks",
    "get_plane",
    "principal_key",
]

STATE_ATTRIBUTE: Final = "governance_checks"
REASON_RATE_LIMITED: Final = "rate_limited"
REASON_DISABLED: Final = "not_found"


def principal_key(scope: IdentityScope) -> str:
    """``<cloud>:<customer>:<principal id>`` from the derived scope (never a header)."""
    principal = scope.to_contract().principal.principal_id.root
    return f"{scope.cloud}:{scope.customer_id}:{principal}"


class GovCheckRateLimiter:
    """Token bucket per principal: ``rate_per_minute`` refill, ``burst`` capacity."""

    def __init__(
        self,
        rate_per_minute: int,
        burst: int,
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if rate_per_minute < 1 or burst < 1:
            raise ValueError("rate_per_minute and burst must be at least 1")
        self.rate_per_minute = rate_per_minute
        self.burst = burst
        self._limiter = TokenBucketLimiter(rate_per_minute / 60.0, burst, clock=clock)

    def acquire(self, scope: IdentityScope) -> None:
        """Take one token; ``RateLimitedError`` (429, ``rate_limited``, Retry-After) when empty.

        The ingest limiter's own message names the producer; it is replaced here.
        """
        try:
            self._limiter.acquire("gov-check:" + principal_key(scope))
        except RateLimitedError as exc:
            wait = exc.retry_after_seconds or 1
            raise RateLimitedError(
                wait, "Too many registration checks; retry later.", reason=REASON_RATE_LIMITED
            ) from None


@dataclass(frozen=True, slots=True)
class GovCheckPlane:
    """What the route uses: the engine, the limiter and the clock."""

    checker: RegistrationChecker
    limiter: GovCheckRateLimiter
    clock: Callable[[], datetime]
    stats: dict[str, int] = field(default_factory=dict)

    def count(self, reason: str) -> None:
        self.stats[reason] = self.stats.get(reason, 0) + 1


def configure_governance_checks(app: FastAPI, plane: GovCheckPlane | None) -> None:
    setattr(app.state, STATE_ATTRIBUTE, plane)


def get_plane(request: Request) -> GovCheckPlane:
    """The installed plane, else 404 (the check is switched off in this deployment)."""
    plane = getattr(request.app.state, STATE_ATTRIBUTE, None)
    if not isinstance(plane, GovCheckPlane):
        raise NotFoundError("No such route.", reason=REASON_DISABLED)
    return plane
