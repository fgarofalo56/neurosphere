"""Constants, small value types and the status view of the decision API (PRP-114)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from pydantic import BaseModel, ConfigDict, Field

__all__ = [
    "AGENT_NOT_REGISTERED",
    "FAILURE_MODE_HEADER",
    "FAIL_OPEN_HEADER",
    "GUARD_UNAVAILABLE",
    "MAX_BODY_BYTES",
    "MAX_FAIL_OPEN_REPORT",
    "MAX_TRACKED_PRODUCERS",
    "SUBJECT_NOT_PERMITTED",
    "SUBJECT_OUT_OF_SCOPE",
    "AgentFacts",
    "DecideCounters",
    "DecideStatusView",
    "ProducerDecideStatus",
]

#: 403 reason for an agent the producer may not ask about (another customer, another cloud, a
#: source it does not hold, unknown): one body for every case.
SUBJECT_NOT_PERMITTED: Final = "subject_not_permitted"
#: Reason code when request subjects outside the agent's domain were ignored for matching; the
#: count goes in a second code ``subject_out_of_scope_<n>`` (never which ids).
SUBJECT_OUT_OF_SCOPE: Final = "subject_out_of_scope"
#: Reason code of the ``audit`` answer for an unregistered agent of the producer's own sources.
AGENT_NOT_REGISTERED: Final = "agent_not_registered"
#: The SDK guard's reason when it answered without the service (``fail_closed`` deny).
GUARD_UNAVAILABLE: Final = "guard_unavailable"

#: Response header: the stored ``EnforcementSetting.sdk_failure_mode`` (a hint; the app's own
#: setting wins in the SDK).
FAILURE_MODE_HEADER: Final = "X-NS-Guard-Failure-Mode"
#: Request header: how many fail-open answers the guard gave since its last successful call.
FAIL_OPEN_HEADER: Final = "X-NS-Guard-Fail-Open"
#: Largest fail-open count one report may carry (bigger values are clipped, never trusted more).
MAX_FAIL_OPEN_REPORT: Final = 1_000_000
#: The request body cap (a decision request is a few hundred bytes; 20 asset ids fit easily).
MAX_BODY_BYTES: Final = 32 * 1024


@dataclass(frozen=True, slots=True)
class AgentFacts:
    """What the decision path keeps from the catalog agent: where it lives and through which
    source it reports. Never returned to a caller."""

    agent_id: str
    cloud: str
    customer_id: str
    domain_id: str
    source_id: str
    lifecycle_status: str


class ProducerDecideStatus(BaseModel):
    """Per-producer counters on this API replica (process-local, reset on restart)."""

    model_config = ConfigDict(extra="forbid")

    producer_id: str
    calls: int = 0
    allow: int = 0
    deny: int = 0
    audit: int = 0
    rate_limited: int = 0
    not_permitted: int = 0
    fail_open_reported: int = 0
    last_fail_open_report_at: str | None = None
    last_seen_at: str | None = None


@dataclass(slots=True)
class _ProducerCounts:
    cloud: str
    customer_id: str
    calls: int = 0
    allow: int = 0
    deny: int = 0
    audit: int = 0
    rate_limited: int = 0
    not_permitted: int = 0
    fail_open_reported: int = 0
    last_fail_open_report_at: str | None = None
    last_seen_at: str | None = None


#: Producers tracked per replica (oldest-seen dropped beyond this; producers are few).
MAX_TRACKED_PRODUCERS: Final = 10_000


class DecideCounters:
    """Process-local per-producer counters (``governance_decide_*``); ids and counts only."""

    def __init__(self) -> None:
        self._by_producer: dict[str, _ProducerCounts] = {}
        self.fail_open_reports_total = 0
        self.audit_failures = 0
        self.notify_failures = 0

    def _entry(self, producer_id: str, cloud: str, customer_id: str) -> _ProducerCounts:
        entry = self._by_producer.get(producer_id)
        if entry is None:
            if len(self._by_producer) >= MAX_TRACKED_PRODUCERS:
                oldest = min(
                    self._by_producer, key=lambda k: self._by_producer[k].last_seen_at or ""
                )
                del self._by_producer[oldest]
            entry = self._by_producer[producer_id] = _ProducerCounts(cloud, customer_id)
        return entry

    def seen(self, producer_id: str, cloud: str, customer_id: str, at: str) -> None:
        entry = self._entry(producer_id, cloud, customer_id)
        entry.calls += 1
        entry.last_seen_at = at

    def count(self, producer_id: str, cloud: str, customer_id: str, outcome: str) -> None:
        """``outcome``: an effect, ``rate_limited`` or ``not_permitted``."""
        entry = self._entry(producer_id, cloud, customer_id)
        if outcome in ("allow", "deny", "audit", "rate_limited", "not_permitted"):
            setattr(entry, outcome, getattr(entry, outcome) + 1)

    def fail_open(self, producer_id: str, cloud: str, customer_id: str, n: int, at: str) -> None:
        entry = self._entry(producer_id, cloud, customer_id)
        entry.fail_open_reported += n
        entry.last_fail_open_report_at = at
        self.fail_open_reports_total += 1

    def for_customer(self, cloud: str, customer_id: str) -> list[ProducerDecideStatus]:
        """The rows of one cloud and customer, by producer id (never another customer's)."""
        return [
            ProducerDecideStatus(
                producer_id=producer_id,
                calls=e.calls,
                allow=e.allow,
                deny=e.deny,
                audit=e.audit,
                rate_limited=e.rate_limited,
                not_permitted=e.not_permitted,
                fail_open_reported=e.fail_open_reported,
                last_fail_open_report_at=e.last_fail_open_report_at,
                last_seen_at=e.last_seen_at,
            )
            for producer_id, e in sorted(self._by_producer.items())
            if e.cloud == cloud and e.customer_id == customer_id
        ]


class DecideStatusView(BaseModel):
    """``GET /api/v1/governance/decide/status``: the caller's customer's producers only."""

    model_config = ConfigDict(extra="forbid")

    advisory: bool = Field(
        default=True,
        description="The SDK guard is cooperative: an agent that does not ask is not constrained.",
    )
    rate_limit_per_minute: int
    sdk_failure_mode: str
    producers: list[ProducerDecideStatus]
    note: str = (
        "Counters are per API replica since its start. A guard that never reconnects reports no "
        "fail-open count."
    )
