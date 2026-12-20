"""Shared world for the PRP-133 core ticketing tests: an incident, a rule, scopes, a clock.

Everything is synthetic: ids follow the contract grammars and no value comes from a live system.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from neurosphere_contracts.scope.v1.identity_scope import IdentityScope as ContractScope
from neurosphere_core.incidents import (
    AlertRule,
    AlertSignal,
    StoredIncident,
    build_rule,
    in_memory_incident_stores,
    open_or_append,
    with_changes,
)
from neurosphere_core.incidents.store import IncidentStores
from neurosphere_core.scope import IdentityScope

CUSTOMER = "acme"
CLOUD = "commercial"
NOW = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)
DOMAIN_A = f"{CLOUD}:{CUSTOMER}:catalog:domain:a"
DOMAIN_B = f"{CLOUD}:{CUSTOMER}:catalog:domain:b"
AGENT_A = "commercial:acme:foundry:agent:triage-bot"
AGENT_HIDDEN = "commercial:acme:foundry:agent:payroll-bot"
REPOSITORY = "example-org/ns-tickets"
HOST = "api.github.com"
DEEP_LINK = "https://console.example.test/incidents/inc-1"
KEY = "ticket-key-one"
REQUESTER = "commercial:acme:entra:person:p-" + "a" * 64


def principal_id(hex_char: str) -> str:
    return f"commercial:{CUSTOMER}:entra:person:p-{hex_char * 64}"


def make_scope(hex_char: str, roles: Sequence[tuple[str, Sequence[str]]]) -> IdentityScope:
    allowed = sorted({d for _, ds in roles for d in ds})
    payload: dict[str, Any] = {
        "schema_version": "1.0.0",
        "cloud": CLOUD,
        "customer_id": CUSTOMER,
        "principal": {
            "principal_id": principal_id(hex_char),
            "principal_pseudonym": f"p-{hex_char * 64}",
            "principal_kind": "user",
        },
        "roles": [{"role": role, "domain_ids": list(domains)} for role, domains in roles],
        "allowed_domains": allowed,
        "allowed_resources": [],
        "policy_version": "v1",
        "derived_at": "2026-01-01T00:00:00Z",
        "scope_hash": "sha256:" + hashlib.sha256(hex_char.encode()).hexdigest(),
    }
    return IdentityScope._from_verified_contract(ContractScope.model_validate(payload))


def make_rule(display_name: str = "Critical violations") -> AlertRule:
    return build_rule(
        {
            "display_name": display_name,
            "domain_id": DOMAIN_A,
            "source": "policy_violation",
            "conditions": {"min_severity": "medium", "count_threshold": 1, "window_minutes": 60},
            "on_match": "notify_and_open_incident",
            "enabled": True,
            "severity": "high",
            "cooldown_minutes": 15,
        },
        alert_rule_id="violations",
        version=1,
        cloud=CLOUD,
        customer_id=CUSTOMER,
    )


def make_signal(key: str = "v1") -> AlertSignal:
    return AlertSignal(
        source="policy_violation",
        cloud=CLOUD,
        customer_id=CUSTOMER,
        domain_id=DOMAIN_A,
        subject_id=AGENT_A,
        severity="high",
        observed_at=NOW,
        dedup_key=key,
        evidence=(("policy_violation", f"violation-{key}"),),
        affected_entity_ids=(AGENT_A, AGENT_HIDDEN),
    )


async def open_incident(
    stores: IncidentStores | None = None,
) -> tuple[IncidentStores, StoredIncident]:
    stores = stores or in_memory_incident_stores()
    outcome = await open_or_append(stores.incidents, make_rule(), AGENT_A, [make_signal()], NOW)
    assert outcome.stored is not None
    return stores, outcome.stored


def with_title(stored: StoredIncident, title: str) -> StoredIncident:
    incident = with_changes(stored.incident, title=title)
    return StoredIncident(incident=incident, etag=stored.etag)


async def only_agent_a(entity_id: str) -> bool:
    return entity_id == AGENT_A
