"""Which signals were verified and built (docs/connectors/verification/github-copilot.md)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final, Literal

__all__ = ["AUDIT_EVENTS", "SEATS", "SIGNALS", "USAGE_METRICS", "Signal"]

SEATS: Final = "seats"
USAGE_METRICS: Final = "usage_metrics"
AUDIT_EVENTS: Final = "audit_events"


@dataclass(frozen=True, slots=True)
class Signal:
    name: str
    status: Literal["built", "not_built"]
    note: str


SIGNALS: Final = (
    Signal(SEATS, "built", "REST seats listing (public preview), counts only"),
    Signal(USAGE_METRICS, "built", "organization 28-day report API, daily aggregates only"),
    Signal(
        AUDIT_EVENTS,
        "not_built",
        "audit events: not built. copilot.* events cover seat and policy administration only; "
        "the enterprise endpoint is classic-PAT only and the timestamp unit, phrase filter and "
        "plan are not verified (OPEN)",
    ),
)
