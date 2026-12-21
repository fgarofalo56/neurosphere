"""Shared builders for the PRP-130 core tests (campaigns, facts, obligations)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from neurosphere_core.catalog.attestation import (
    AttestationCampaign,
    Obligation,
    OwnerFact,
    SubjectFact,
    plan_campaign,
)

CUSTOMER = "acme"
DOMAIN = "commercial:acme:catalog:domain:a"
OTHER_DOMAIN = "commercial:acme:catalog:domain:b"
NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


def person(char: str) -> str:
    return f"commercial:{CUSTOMER}:entra:person:p-{char * 64}"


def campaign(**changes: Any) -> AttestationCampaign:
    base: dict[str, Any] = {
        "campaign_id": "q1-agents",
        "cloud": "commercial",
        "customer_id": CUSTOMER,
        "domain_id": DOMAIN,
        "title": "Quarterly agent attestation",
        "attestation_kind": "agent_attestation",
        "first_due_at": "2026-12-20T00:00:00Z",
        "reminder_offsets_days": [7, 1],
        "escalation_days": 7,
        "status": "active",
        "created_by": person("b"),
        "created_at": "2026-12-01T00:00:00Z",
        "updated_at": "2026-12-01T00:00:00Z",
        "activated_at": "2026-12-01T00:00:00Z",
    }
    base.update(changes)
    return AttestationCampaign.model_validate(base)


def agent(name: str, owners: tuple[OwnerFact, ...], domain: str = DOMAIN, **kw: Any) -> SubjectFact:
    return SubjectFact(
        subject_id=f"commercial:{CUSTOMER}:foundry:agent:{name}",
        subject_type="agent",
        domain_id=domain,
        active=kw.pop("active", True),
        tags=kw.pop("tags", ()),
        owners=owners,
        maker=kw.pop("maker", None),
    )


def person_owner(name: str, char: str, active: bool = True) -> OwnerFact:
    return OwnerFact(f"commercial:{CUSTOMER}:catalog:owner:{name}", "person", person(char), active)


def group_owner(name: str) -> OwnerFact:
    return OwnerFact(f"commercial:{CUSTOMER}:catalog:owner:{name}", "group", None, True)


def obligations(
    c: AttestationCampaign, facts: list[SubjectFact], cycle: int = 1
) -> list[Obligation]:
    return plan_campaign(c, facts, cycle=cycle)
