"""Shared world for the PRP-132 core tests: scopes, rules, signals and a clock."""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

from neurosphere_contracts.scope.v1.identity_scope import IdentityScope as ContractScope
from neurosphere_core.incidents import AlertRule, AlertSignal, build_rule
from neurosphere_core.scope import IdentityScope

CUSTOMER = "acme"
CLOUD = "commercial"
NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


def dom(name: str, cloud: str = CLOUD, customer: str = CUSTOMER) -> str:
    return f"{cloud}:{customer}:catalog:domain:{name}"


DOMAIN_A = dom("a")
DOMAIN_B = dom("b")
AGENT_A = "commercial:acme:foundry:agent:triage-bot"
AGENT_B = "commercial:acme:foundry:agent:payroll-bot"


def principal_id(hex_char: str, customer: str = CUSTOMER) -> str:
    return f"commercial:{customer}:entra:person:p-{hex_char * 64}"


def make_scope(
    hex_char: str,
    roles: Sequence[tuple[str, Sequence[str]]],
    *,
    kind: str = "user",
    expires: str | None = None,
) -> IdentityScope:
    allowed = sorted({d for _, ds in roles for d in ds})
    payload: dict[str, Any] = {
        "schema_version": "1.0.0",
        "cloud": CLOUD,
        "customer_id": CUSTOMER,
        "principal": {
            "principal_id": principal_id(hex_char)
            if kind == "user"
            else f"commercial:{CUSTOMER}:entra:principal:p-{hex_char * 64}",
            "principal_pseudonym": f"p-{hex_char * 64}",
            "principal_kind": kind,
        },
        "roles": [
            {
                "role": role,
                "domain_ids": list(domains),
                **({"expires_at": expires} if expires else {}),
            }
            for role, domains in roles
        ],
        "allowed_domains": allowed,
        "allowed_resources": [],
        "policy_version": "v1",
        "derived_at": "2026-01-01T00:00:00Z",
        "scope_hash": "sha256:" + hashlib.sha256(hex_char.encode()).hexdigest(),
    }
    return IdentityScope._from_verified_contract(ContractScope.model_validate(payload))


def rule_body(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "display_name": "Critical violations",
        "domain_id": DOMAIN_A,
        "source": "policy_violation",
        "conditions": {"min_severity": "medium", "count_threshold": 1, "window_minutes": 60},
        "on_match": "notify_and_open_incident",
        "enabled": True,
        "severity": "high",
        "cooldown_minutes": 15,
    }
    body.update(overrides)
    return body


def make_rule(rule_id: str = "violations", version: int = 1, **overrides: Any) -> AlertRule:
    return build_rule(
        rule_body(**overrides),
        alert_rule_id=rule_id,
        version=version,
        cloud=CLOUD,
        customer_id=CUSTOMER,
    )


def signal(
    key: str,
    *,
    subject: str | None = AGENT_A,
    at: datetime = NOW,
    severity: str = "high",
    domain: str = DOMAIN_A,
    source: str = "policy_violation",
) -> AlertSignal:
    return AlertSignal(
        source=source,
        cloud=CLOUD,
        customer_id=CUSTOMER,
        domain_id=domain,
        subject_id=subject,
        severity=severity,
        observed_at=at,
        dedup_key=key,
        evidence=(("policy_violation", f"violation-{key}"),),
        affected_entity_ids=(subject,) if subject else (),
    )


class Clock:
    def __init__(self, start: datetime = NOW) -> None:
        self.now = start

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **delta: float) -> None:
        self.now += timedelta(**delta)
