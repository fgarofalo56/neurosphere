"""Harness for the PRP-132 route tests: the factory app (every registered router), the PRP-06
dev-issuer authz harness with a recording denial recorder, an in-memory audit, the incident
service installed on ``app.state`` exactly as the builder installs it, and a publisher fake.
Synthetic ``contoso`` ids only."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from authz.authz_helpers import (  # pyright: ignore[reportMissingImports]
    FINANCE,
    OPERATIONS,
    Harness,
    RecordingDenials,
    harness,
    policy,
    principal_id_for,
    role,
)
from neurosphere_api.incidents import configure_incidents
from neurosphere_core.actions.permissions import GrantTablePermissionRechecker
from neurosphere_core.audit import AuditRepository, InMemoryAuditStore
from neurosphere_core.auth.scope import Role, customer_control_domain_id
from neurosphere_core.incidents import (
    AlertSignal,
    IncidentStores,
    StoredIncident,
    build_rule,
    in_memory_incident_stores,
    open_or_append,
)
from neurosphere_core.incidents.service import IncidentService

BASE = "/api/v1/incidents"
RULES = "/api/v1/admin/alert-rules"
CONTROL = customer_control_domain_id("commercial", "contoso")
#: Steward of FINANCE (incident.manage).
STEWARD = "00000000-0000-4000-8000-0000000000b1"
#: Admin of FINANCE (data.read, config.manage in FINANCE only; no incident.manage).
ADMIN = "00000000-0000-4000-8000-0000000000b2"
#: Viewer of FINANCE (data.read only).
VIEWER = "00000000-0000-4000-8000-0000000000b3"
#: Steward of OPERATIONS only.
OUTSIDER = "00000000-0000-4000-8000-0000000000b4"
#: No role at all.
NOBODY = "00000000-0000-4000-8000-0000000000b5"
#: Admin of the customer control domain (customer-level config.manage).
CUSTOMER_ADMIN = "00000000-0000-4000-8000-0000000000b6"
#: Security auditor of FINANCE (no data.read).
AUDITOR = "00000000-0000-4000-8000-0000000000b7"
#: Steward of FINANCE whose assignment expires one second in.
EXPIRED = "00000000-0000-4000-8000-0000000000b8"

FIN_AGENT = "commercial:contoso:foundry:agent:claims-bot"
OPS_AGENT = "commercial:contoso:foundry:agent:ops-bot"


class Published:
    def __init__(self) -> None:
        self.events: list[Any] = []

    async def publish(self, event: Any) -> list[Any]:
        self.events.append(event)
        return []


@dataclass
class IncidentWorld:
    h: Harness
    audit: AuditRepository
    stores: IncidentStores
    service: IncidentService
    denials: RecordingDenials
    assignees: GrantTablePermissionRechecker
    published: Published
    seeded: dict[str, StoredIncident] = field(default_factory=dict)

    @property
    def client(self) -> Any:
        return self.h.client

    def auth(self, who: str | None, **extra: str) -> dict[str, str]:
        headers = dict(self.h.auth(who)) if who else {}
        headers.update(extra)
        return headers

    def get(self, who: str | None, path: str, **params: Any) -> Any:
        return self.client.get(path, headers=self.auth(who), params=params or None)

    def post(self, who: str | None, path: str, body: Any = None, etag: str | None = None) -> Any:
        headers = self.auth(who, **({"If-Match": etag} if etag else {}))
        return self.client.post(path, json=body if body is not None else {}, headers=headers)

    def put(self, who: str | None, path: str, body: Any, etag: str | None = None) -> Any:
        headers = self.auth(who, **({"If-Match": etag} if etag else {}))
        return self.client.put(path, json=body, headers=headers)

    def records(self, chain: str = "contoso.finance") -> list[Any]:
        return list(asyncio.run(self.audit.read_range(chain, start=0, limit=500)))

    def now(self) -> datetime:
        return datetime.fromtimestamp(self.h.clock.now, UTC)

    def seed(
        self,
        domain: str = FINANCE,
        subject: str = FIN_AGENT,
        rule_id: str = "r1",
        occurrence: str = "1",
    ) -> str:
        """Open one incident in ``domain`` through the evaluator's grouping (system path)."""
        rule = build_rule(
            rule_body(domain=domain),
            alert_rule_id=rule_id,
            version=1,
            cloud="commercial",
            customer_id="contoso",
        )
        signal = AlertSignal(
            source="policy_violation",
            cloud="commercial",
            customer_id="contoso",
            domain_id=domain,
            subject_id=subject,
            severity="high",
            observed_at=self.now(),
            dedup_key=f"violation:{rule_id}:{subject}:{occurrence}",
            evidence=(("policy_violation", "violation-1"),),
            affected_entity_ids=(subject,),
        )
        outcome = asyncio.run(
            open_or_append(self.stores.incidents, rule, subject, [signal], self.now())
        )
        assert outcome.stored is not None
        incident_id = outcome.stored.incident.incident_id.root
        self.seeded[incident_id] = outcome.stored
        return incident_id

    def etag(self, who: str, incident_id: str) -> str:
        response = self.get(who, f"{BASE}/{incident_id}")
        assert response.status_code == 200, response.text
        return response.headers["ETag"]


def rule_body(domain: str = FINANCE, **patch: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "display_name": "Violations",
        "domain_id": domain,
        "source": "policy_violation",
        "conditions": {"min_severity": "medium", "count_threshold": 1, "window_minutes": 60},
        "on_match": "notify_and_open_incident",
        "enabled": True,
        "severity": "high",
        "cooldown_minutes": 15,
    }
    body.update(patch)
    return body


def build() -> IncidentWorld:
    denials = RecordingDenials()
    h = harness(
        policy(STEWARD, role(Role.DOMAIN_STEWARD, FINANCE)),
        policy(ADMIN, role(Role.ADMIN, FINANCE, expires_in=86_400)),
        policy(VIEWER, role(Role.VIEWER, FINANCE)),
        policy(OUTSIDER, role(Role.DOMAIN_STEWARD, OPERATIONS)),
        policy(NOBODY),
        policy(
            CUSTOMER_ADMIN,
            role(Role.ADMIN, CONTROL, expires_in=86_400),
            memberships=(FINANCE, OPERATIONS, CONTROL),
        ),
        policy(AUDITOR, role(Role.SECURITY_AUDITOR, FINANCE, expires_in=86_400)),
        policy(EXPIRED, role(Role.DOMAIN_STEWARD, FINANCE, expires_in=1)),
        routers={},
        denials=denials,
    )
    audit = AuditRepository(InMemoryAuditStore())
    h.app.state.audit_repository = audit
    stores = in_memory_incident_stores()
    assignees = GrantTablePermissionRechecker()
    published = Published()

    def now() -> datetime:
        return datetime.fromtimestamp(h.clock.now, UTC)

    service = IncidentService(stores, audit, assignees=assignees, publisher=published, clock=now)
    configure_incidents(h.app, service, None)
    return IncidentWorld(
        h=h,
        audit=audit,
        stores=stores,
        service=service,
        denials=denials,
        assignees=assignees,
        published=published,
    )


def person(object_id: str) -> str:
    return principal_id_for(object_id)
