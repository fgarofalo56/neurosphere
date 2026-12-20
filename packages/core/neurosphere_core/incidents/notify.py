"""Incident notification events (PRP-132): PRP-110's ``incident_opened`` and
``incident_status_changed`` classes, published through PRP-107's ``NotificationPublisher``.

An event holds the incident's canonical id, its domain, its severity, a title built from the
incident's fixed template and an application-relative link: no entity title, no comment, no
evidence. Recipients are PRP-107 subscriptions on the incident's domain (its scope rule), never
addresses on the rule. Dedup keys are ``incident:<id>:opened`` and
``incident:<id>:status:<status>:v<version>``, so a crash between opening and notifying
re-publishes the same key and the outbox delivers once.
"""

from __future__ import annotations

from typing import Any, Final, Protocol
from urllib.parse import urlencode

from neurosphere_contracts.actions.v1.target_ref import TargetRef

from neurosphere_core.incidents.models import (
    INCIDENT_ENTITY_TYPE,
    Incident,
    incident_canonical_id,
)
from neurosphere_core.notifications.models import NotificationEvent

__all__ = [
    "DEDUP_WINDOW_SECONDS",
    "EVENT_OPENED",
    "EVENT_STATUS_CHANGED",
    "Publisher",
    "incident_link",
    "opened_event",
    "status_changed_event",
]

EVENT_OPENED: Final = "incident_opened"
EVENT_STATUS_CHANGED: Final = "incident_status_changed"
#: A week: longer than any evaluator outage the dedup must cover.
DEDUP_WINDOW_SECONDS: Final = 7 * 86_400
_PAGE: Final = "/incidents/detail"


class Publisher(Protocol):
    async def publish(self, event: NotificationEvent) -> Any: ...


def incident_link(incident: Incident) -> str:
    query = {"domain_id": incident.domain_id.root, "incident_id": incident.incident_id.root}
    return f"{_PAGE}?{urlencode(query)}"


def _event(incident: Incident, event_class: str, title: str, dedup_key: str) -> NotificationEvent:
    return NotificationEvent(
        event_class=event_class,
        customer_id=incident.customer_id.root,
        cloud=incident.cloud.root,
        domain_id=incident.domain_id.root,
        subject=TargetRef(
            canonical_id=incident_canonical_id(
                incident.cloud.root, incident.customer_id.root, incident.incident_id.root
            ),
            entity_type=INCIDENT_ENTITY_TYPE,
        ),
        title=title,
        severity=incident.severity.root,
        link=incident_link(incident),
        correlation_id=incident.correlation_id,
        dedup_key=dedup_key,
        dedup_window_seconds=DEDUP_WINDOW_SECONDS,
    )


def opened_event(incident: Incident) -> NotificationEvent:
    return _event(
        incident,
        EVENT_OPENED,
        f"Incident opened: {incident.title}",
        f"incident:{incident.incident_id.root}:opened",
    )


def status_changed_event(incident: Incident) -> NotificationEvent:
    status = incident.status.root
    return _event(
        incident,
        EVENT_STATUS_CHANGED,
        f"Incident {status}: {incident.title}",
        f"incident:{incident.incident_id.root}:status:{status}:v{incident.version}",
    )
