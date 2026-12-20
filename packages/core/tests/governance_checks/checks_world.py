"""Shared fixtures for the PRP-129 core tests: scopes, catalog entities and request bodies.

Entities are built from the contract's own valid examples, re-pointed at synthetic ``acme`` ids.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from neurosphere_contracts.catalog.v1.agent import Agent
from neurosphere_contracts.catalog.v1.agent_version import AgentVersion
from neurosphere_contracts.policy.v1.registration_check_request import RegistrationCheckRequest
from neurosphere_contracts.scope.v1.identity_scope import IdentityScope as ContractScope
from neurosphere_core.governance.checks import CheckSettings, RegistrationChecker
from neurosphere_core.governance.checks.memory import (
    InMemoryApprovalReader,
    InMemoryCatalogReader,
    InMemoryRiskReader,
    InMemoryViolationReader,
)
from neurosphere_core.scope import IdentityScope

_EXAMPLES = (
    Path(__file__).resolve().parents[4]
    / "packages"
    / "contracts"
    / "schemas"
    / "catalog"
    / "v1"
    / "examples"
    / "valid"
)
CUSTOMER = "acme"
NOW = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)
HASH_A = "sha256:" + "a" * 64
HASH_B = "sha256:" + "b" * 64


def dom(name: str, cloud: str = "commercial", customer: str = CUSTOMER) -> str:
    return f"{cloud}:{customer}:catalog:domain:{name}"


DOMAIN_A = dom("a")
DOMAIN_B = dom("b")
AGENT_A = "commercial:acme:foundry:agent:triage-bot"
VERSION_A = "commercial:acme:foundry:agent_version:triage-bot/v2"
VERSION_A1 = "commercial:acme:foundry:agent_version:triage-bot/v1"
AGENT_B = "commercial:acme:foundry:agent:payroll-bot"
VERSION_B = "commercial:acme:foundry:agent_version:payroll-bot/v1"
MISSING = "commercial:acme:foundry:agent_version:ghost-bot/v1"
OTHER_CUSTOMER = "commercial:globex:foundry:agent_version:triage-bot/v2"
GOV_VERSION = "government:acme:foundry:agent_version:triage-bot/v2"


def _example(name: str) -> dict[str, Any]:
    return json.loads((_EXAMPLES / name).read_text(encoding="utf-8"))


def agent(entity_id: str = AGENT_A, domain: str = DOMAIN_A, **patch: Any) -> Agent:
    raw = _example("agent.minimal-and-typical.json")
    cloud, customer = entity_id.split(":")[:2]
    raw.update(
        id=entity_id,
        cloud=cloud,
        customer_id=customer,
        domain_id=domain,
        current_version_id=None,
        external_agent_id=None,
        attributes=None,
    )
    raw.update(patch)
    return Agent.model_validate(raw)


def version(
    entity_id: str = VERSION_A,
    agent_id: str = AGENT_A,
    domain: str = DOMAIN_A,
    *,
    approval: str | None = "approved",
    semver: str | None = "2.0.0",
    config_hash: str | None = HASH_A,
    **patch: Any,
) -> AgentVersion:
    raw = _example("agent_version.approved.json")
    cloud, customer = entity_id.split(":")[:2]
    raw.update(
        id=entity_id,
        cloud=cloud,
        customer_id=customer,
        domain_id=domain,
        agent_id=agent_id,
        semver=semver,
        config_hash=config_hash,
    )
    if approval is None:
        raw["approval"] = None
    else:
        raw["approval"] = {**raw["approval"], "state": approval}
    raw.update(patch)
    return AgentVersion.model_validate(raw)


def make_scope(
    hex_char: str,
    roles: Sequence[tuple[str, Sequence[str]]],
    *,
    cloud: str = "commercial",
    kind: str = "service_principal",
    expires: str | None = None,
) -> IdentityScope:
    allowed = sorted({d for _, ds in roles for d in ds})
    segment = "person" if kind == "user" else "principal"
    payload: dict[str, Any] = {
        "schema_version": "1.0.0",
        "cloud": cloud,
        "customer_id": CUSTOMER,
        "principal": {
            "principal_id": f"{cloud}:{CUSTOMER}:entra:{segment}:p-{hex_char * 64}",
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


#: CI principal with viewer on DOMAIN_A (registration.check + data.read there).
CI = make_scope("c", [("viewer", [DOMAIN_A])])
#: Viewer of DOMAIN_B only.
CI_B = make_scope("d", [("viewer", [DOMAIN_B])])
#: Security auditor of DOMAIN_A (no registration.check, no data.read).
AUDITOR = make_scope("e", [("security_auditor", [DOMAIN_A])])


def request(
    *,
    agent_id: str | None = None,
    agent_version_id: str | None = VERSION_A,
    semver: str | None = None,
    config_hash: str | None = None,
) -> RegistrationCheckRequest:
    return RegistrationCheckRequest.model_validate(
        {
            "schema_version": "1.0.0",
            "agent_id": agent_id,
            "agent_version_id": agent_version_id,
            "semver": semver,
            "config_hash": config_hash,
            "environment": "production",
            "pipeline": {"provider": "github_actions", "run_ref": "acme/triage-bot/runs/7"},
        }
    )


def world(
    *,
    settings: CheckSettings | None = None,
    entities: Sequence[Agent | AgentVersion] | None = None,
) -> tuple[RegistrationChecker, InMemoryCatalogReader, InMemoryViolationReader, InMemoryRiskReader]:
    catalog = InMemoryCatalogReader()
    catalog.add(
        *(
            entities
            if entities is not None
            else (
                agent(),
                version(),
                agent(AGENT_B, DOMAIN_B),
                version(VERSION_B, AGENT_B, DOMAIN_B),
            )
        )
    )
    violations = InMemoryViolationReader()
    risk = InMemoryRiskReader()
    checker = RegistrationChecker(
        catalog,
        settings=settings,
        approvals=InMemoryApprovalReader(),
        violations=violations,
        risk=risk,
        id_factory=lambda: "chk-test",
    )
    return checker, catalog, violations, risk


def statuses(response: Any) -> dict[str, tuple[str, str]]:
    return {c.check: (c.status, c.reason_code.root) for c in response.checks}
