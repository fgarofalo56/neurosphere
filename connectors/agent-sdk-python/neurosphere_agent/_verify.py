"""``ConnectionCheck``: the result of ``verify_connection`` and ``emit_event``."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from neurosphere_agent._client import Outcome, Reason

__all__ = ["ConnectionCheck", "from_outcome"]

_NEXT_STEP: Final = {
    Reason.OK: "Nothing to do: the edge accepted the request.",
    Reason.NOT_CONFIGURED: (
        "Call neurosphere_agent.init() with the ingest URL and token, or set "
        "NS_AGENT_INGEST_URL and NS_AGENT_INGEST_TOKEN, then try again."
    ),
    Reason.INGEST_NOT_CONFIGURED: (
        "The edge is reachable but ingest is not switched on there. Ask the NeuroSphere "
        "operator to configure ingest producers, then try again."
    ),
    Reason.UNAUTHORIZED: (
        "The edge rejected the token. Check that NS_AGENT_INGEST_TOKEN is the producer "
        "credential issued for this agent and has not been rotated or revoked."
    ),
    Reason.RATE_LIMITED: (
        "The edge is rate limiting this producer. Wait a few seconds and try again, or ask "
        "the operator to raise the ingest rate limit."
    ),
    Reason.UNREACHABLE: (
        "The edge could not be reached. Check NS_AGENT_INGEST_URL, DNS, proxies and "
        "firewall rules from this host."
    ),
    Reason.UNSUPPORTED_MEDIA_TYPE: (
        "The edge refused the request format. Check that the URL points at the NeuroSphere "
        "ingest edge (not a proxy or another service) and that this SDK version matches it."
    ),
    Reason.REJECTED: (
        "The edge rejected the request. Check that the SDK version matches the edge version."
    ),
    Reason.SERVER_ERROR: (
        "The edge hit an internal error. Try again shortly; if it persists, ask the operator "
        "to check the API logs."
    ),
}


@dataclass(frozen=True)
class ConnectionCheck:
    """Outcome of a connection check. Never carries the credential or a response body."""

    ok: bool
    reason: str
    next_step: str
    status: int | None = None


def from_outcome(outcome: Outcome) -> ConnectionCheck:
    return ConnectionCheck(
        ok=outcome.ok,
        reason=outcome.reason,
        next_step=_NEXT_STEP.get(outcome.reason, _NEXT_STEP[Reason.REJECTED]),
        status=outcome.status,
    )


def not_configured() -> ConnectionCheck:
    return ConnectionCheck(False, Reason.NOT_CONFIGURED, _NEXT_STEP[Reason.NOT_CONFIGURED])
