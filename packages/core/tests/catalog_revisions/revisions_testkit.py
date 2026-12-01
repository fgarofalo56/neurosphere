"""Builders shared by the revision suites (not a test module)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from neurosphere_contracts.catalog.v1.agent import Agent
from neurosphere_contracts.catalog.v1.entity_revision import EntityRevision
from neurosphere_contracts.scope.v1.identity_scope import IdentityScope as ContractScope
from neurosphere_core.catalog.revisions import build_revision
from neurosphere_core.scope import IdentityScope

_VALID = Path(__file__).resolve().parents[3] / "contracts/schemas/catalog/v1/examples/valid"
NS = "contoso"
FINANCE = f"commercial:{NS}:neurosphere:domain:finance"
RETAIL = f"commercial:{NS}:neurosphere:domain:retail"
AGENT_ID = f"commercial:{NS}:foundry:agent:invoice-bot"
ACTOR = f"commercial:{NS}:entra:person:psn_0123456789abcdef"


def make_scope(
    domains: list[str], *, customer: str = NS, cloud: str = "commercial"
) -> IdentityScope:
    contract = ContractScope.model_validate(
        {
            "schema_version": "1.0.0",
            "cloud": cloud,
            "customer_id": customer,
            "principal": {
                "principal_id": f"{cloud}:{customer}:entra:person:psn_0123456789abcdef",
                "principal_pseudonym": "p-7f3a9c21",
                "principal_kind": "user",
            },
            "roles": [],
            "allowed_domains": domains,
            "allowed_resources": [],
            "policy_version": "v1",
            "derived_at": "2026-10-10T00:00:00Z",
            "scope_hash": "sha256:" + hashlib.sha256(b"scope").hexdigest(),
        }
    )
    return IdentityScope._from_verified_contract(contract)  # pyright: ignore[reportPrivateUsage]


def agent(version: int = 1, *, domain: str = FINANCE, **patch: Any) -> Agent:
    raw = json.loads((_VALID / "agent.minimal-and-typical.json").read_text(encoding="utf-8"))
    raw.update(
        id=AGENT_ID,
        customer_id=NS,
        domain_id=domain,
        current_version_id=None,
        external_agent_id=None,
        version=version,
        etag=f"etag-{version}",
        updated_at=f"2026-11-0{min(version, 9)}T00:00:00Z",
        display_name="Invoice bot",
    )
    raw.update(patch)
    return Agent.model_validate(raw)


def revision(
    version: int = 1, *, previous: Agent | None = None, domain: str = FINANCE, **patch: Any
) -> EntityRevision:
    entity = agent(version, domain=domain, **patch)
    return build_revision(
        entity,
        operation="create" if previous is None else "update",
        previous=previous,
        recorded_by=ACTOR,
        recorded_at="2026-11-30T10:00:00Z",
    )
