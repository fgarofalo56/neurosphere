"""Reason codes of the connector runner. Codes only: no exception text leaves this module.

``reason_of`` maps any exception to a stable machine code. It never reads ``str(exc)``, the
message, the args or the cause, because those may carry URLs with userinfo, tokens or vendor
bodies.
"""

from __future__ import annotations

import asyncio
import re
from typing import Final

import httpx
from neurosphere_connector import TokenRefusedError
from neurosphere_core.errors import NeuroSphereError, RateLimitedError

__all__ = [
    "BINDING_UNAVAILABLE",
    "CLOUD_UNSUPPORTED",
    "CONFIG_OUTSIDE_DEPLOYMENT",
    "CONNECTOR_ERROR",
    "CONNECTOR_NOT_INSTALLED",
    "CONNECTOR_UNREACHABLE",
    "EGRESS_REFUSED",
    "EVENTS_REJECTED",
    "HARD_FAILURE_REASONS",
    "LEASE_LOST",
    "NOT_BUILT",
    "RATE_LIMITED",
    "RUN_TIMEOUT",
    "SALT_UNAVAILABLE",
    "SCOPE_NOT_DECLARED",
    "TOKEN_UNAVAILABLE",
    "WRITE_NOT_SCHEDULED",
    "EgressRefusedError",
    "is_dependency_unavailable",
    "is_hard_failure",
    "reason_of",
]

NOT_BUILT: Final = "not_built"
CONNECTOR_NOT_INSTALLED: Final = "connector_not_installed"
CLOUD_UNSUPPORTED: Final = "connector_cloud_unsupported"
BINDING_UNAVAILABLE: Final = "binding_unavailable"
SALT_UNAVAILABLE: Final = "connector_salt_unavailable"
WRITE_NOT_SCHEDULED: Final = "write_connector_not_scheduled"
TOKEN_UNAVAILABLE: Final = "connector_credential_unavailable"  # noqa: S105 - a reason code
SCOPE_NOT_DECLARED: Final = "connector_scope_not_declared"
RATE_LIMITED: Final = "rate_limited"
RUN_TIMEOUT: Final = "connector_run_timeout"
CONNECTOR_ERROR: Final = "connector_error"
CONNECTOR_UNREACHABLE: Final = "connector_unreachable"
EGRESS_REFUSED: Final = "egress_refused"
LEASE_LOST: Final = "connector_lease_lost"
EVENTS_REJECTED: Final = "events_rejected"
CONFIG_OUTSIDE_DEPLOYMENT: Final = "config_outside_deployment"

#: Codes that will not heal by waiting: the state goes straight to ``failing``.
HARD_FAILURE_REASONS: Final = frozenset(
    {
        "unauthorized",
        "forbidden",
        "invalid_schema",
        "capability_unavailable",
        "internal_error",
        "connector_credential_unavailable",
        SALT_UNAVAILABLE,
        SCOPE_NOT_DECLARED,
        EGRESS_REFUSED,
    }
)

_CODE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")


def is_dependency_unavailable(reason: str | None, *, retryable: bool = True) -> bool:
    """A failure because something the run needs could not be reached: worth a short retry.

    ``revocation_unavailable``, ``policy_store_unavailable`` and the like, a transient dependency
    error and an unreachable vendor host. A hard failure is never one, and neither is an error the
    taxonomy marks not retryable, whatever its reason is called.
    """
    if not retryable or reason is None or reason in HARD_FAILURE_REASONS:
        return False
    return reason.endswith("_unavailable") or reason in (
        "dependency_transient",
        CONNECTOR_UNREACHABLE,
    )


class EgressRefusedError(httpx.TransportError):
    """A request was refused before it left the process. The message is fixed text."""

    def __init__(self, reason: str = EGRESS_REFUSED) -> None:
        super().__init__("egress refused")
        self.reason = reason


def is_hard_failure(exc: BaseException) -> bool:
    """A refusal that will not heal by waiting: non-retryable taxonomy error or egress refusal."""
    if isinstance(exc, EgressRefusedError):
        return True
    if isinstance(exc, TokenRefusedError):
        return True
    return isinstance(exc, NeuroSphereError) and not exc.retryable


def reason_of(exc: BaseException) -> str:
    """The machine reason of ``exc`` (never free text)."""
    if isinstance(exc, EgressRefusedError):
        return exc.reason if _CODE.fullmatch(exc.reason) else EGRESS_REFUSED
    if isinstance(exc, TokenRefusedError):
        return exc.reason if _CODE.fullmatch(exc.reason) else TOKEN_UNAVAILABLE
    if isinstance(exc, RateLimitedError):
        return RATE_LIMITED
    if isinstance(exc, NeuroSphereError):
        reason = exc.reason
        return reason if isinstance(reason, str) and _CODE.fullmatch(reason) else exc.code
    if isinstance(exc, TimeoutError | asyncio.TimeoutError):
        return RUN_TIMEOUT
    if isinstance(exc, httpx.TimeoutException):
        return RUN_TIMEOUT
    if isinstance(exc, httpx.TransportError):
        return CONNECTOR_UNREACHABLE
    return CONNECTOR_ERROR
