"""Attestation notification events (PRP-130): PRP-110's ``attestation_due`` and
``attestation_overdue`` classes, published through PRP-107's ``NotificationPublisher``.

An event holds the obligation's canonical id, its domain, a fixed title per kind, a severity and an
application-relative link: no owner name, no campaign title, no statement, no note. Recipients are
the PRP-107 subscriptions on the obligation's domain (group-addressed, clarification 3); nothing
here names a person. Dedup keys carry the obligation id, its cycle and the offset, so a worker
rerun or a second worker publishes nothing new while a cadence repeat is not suppressed.

A retirement request has no event class of its own in PRP-110 (a follow-up); it uses the generic
``approval_requested`` class with its own fixed title, because it opens a review.
"""

from __future__ import annotations

from typing import Any, Final, Protocol
from urllib.parse import urlencode

from neurosphere_contracts.actions.v1.target_ref import TargetRef

from neurosphere_core.catalog.attestation.models import (
    ATTESTATION_ENTITY_TYPE,
    Obligation,
    attestation_canonical_id,
)
from neurosphere_core.catalog.attestation.reminders import due_dedup_key, overdue_dedup_key
from neurosphere_core.notifications.models import NotificationEvent

__all__ = [
    "DEDUP_WINDOW_SECONDS",
    "EVENT_DUE",
    "EVENT_OVERDUE",
    "EVENT_RETIRE_REQUESTED",
    "Publisher",
    "due_event",
    "overdue_event",
    "retire_requested_event",
]

EVENT_DUE: Final = "attestation_due"
EVENT_OVERDUE: Final = "attestation_overdue"
EVENT_RETIRE_REQUESTED: Final = "approval_requested"
DEDUP_WINDOW_SECONDS: Final = 30 * 86_400
_PAGE: Final = "/attestations"
_NOUN: Final = {
    "owner_recertification": "Owner recertification",
    "agent_attestation": "Agent attestation",
}


class Publisher(Protocol):
    async def publish(self, event: NotificationEvent) -> Any: ...


def _link(obligation: Obligation) -> str:
    query = {"domain_id": obligation.domain_id, "attestation_id": obligation.attestation_id}
    return f"{_PAGE}?{urlencode(query)}"


def _event(
    obligation: Obligation, event_class: str, title: str, severity: str, dedup_key: str
) -> NotificationEvent:
    record = obligation.attestation
    cloud = record.cloud.root
    customer = record.customer_id.root
    return NotificationEvent(
        event_class=event_class,
        customer_id=customer,
        cloud=cloud,
        domain_id=obligation.domain_id,
        subject=TargetRef(
            canonical_id=attestation_canonical_id(cloud, customer, obligation.attestation_id),
            entity_type=ATTESTATION_ENTITY_TYPE,
        ),
        title=title,
        severity=severity,
        link=_link(obligation),
        correlation_id="corr-" + obligation.attestation_id.replace("-", ""),
        dedup_key=dedup_key,
        dedup_window_seconds=DEDUP_WINDOW_SECONDS,
    )


def due_event(obligation: Obligation, offset: int) -> NotificationEvent:
    noun = _NOUN[obligation.attestation.attestation_kind]
    return _event(obligation, EVENT_DUE, f"{noun} due", "medium", due_dedup_key(obligation, offset))


def overdue_event(obligation: Obligation) -> NotificationEvent:
    noun = _NOUN[obligation.attestation.attestation_kind]
    return _event(
        obligation, EVENT_OVERDUE, f"{noun} overdue", "high", overdue_dedup_key(obligation)
    )


def retire_requested_event(obligation: Obligation) -> NotificationEvent:
    return _event(
        obligation,
        EVENT_RETIRE_REQUESTED,
        "Retirement requested: review needed",
        "medium",
        f"attestation:{obligation.attestation_id}:retire_requested",
    )
