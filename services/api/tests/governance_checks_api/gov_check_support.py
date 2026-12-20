"""Harness for the PRP-129 route tests: the factory app (every registered router), the PRP-06
dev-issuer authz harness with a recording denial recorder, the in-memory catalog read through
the real catalog adapter, in-memory policy/risk readers and the plane installed on ``app.state``.
Synthetic ``contoso`` ids only."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from authz.authz_helpers import (  # pyright: ignore[reportMissingImports]
    CUSTOMER,
    FINANCE,
    GOV_FINANCE,
    OPERATIONS,
    TENANT,
    RecordingDenials,
    policy,
    pseudonymizer,
    role,
)
from neurosphere_api.authz.state import configure_authz
from neurosphere_api.governance.checks import (
    GovCheckPlane,
    GovCheckRateLimiter,
    configure_governance_checks,
)
from neurosphere_api.governance.checks.readers import CatalogRepositoryReader
from neurosphere_core.auth.scope import Role
from neurosphere_core.auth.scope.policy import PrincipalPolicy, principal_document_id
from neurosphere_core.cloud import CloudName
from neurosphere_core.governance.checks import CheckSettings, RegistrationChecker
from neurosphere_core.governance.checks.memory import (
    InMemoryApprovalReader,
    InMemoryRiskReader,
    InMemoryViolationReader,
)
from ui_adapters_api.adapter_support import (  # pyright: ignore[reportMissingImports]
    NS,
    World,
    agent_doc,
    agent_id,
    make_world,
)

PATH = "/api/v1/governance/checks/registration"
_EXAMPLES = Path(__file__).resolve().parents[4] / "packages/contracts/schemas/catalog/v1/examples"

#: Service principal (``idtyp: app``) with viewer on FINANCE: the CI principal.
CI_APP = "10000000-0000-4000-8000-0000000000c1"
#: Viewer of OPERATIONS only.
OPS_VIEWER = "10000000-0000-4000-8000-0000000000c2"
#: No role.
NO_ROLE = "10000000-0000-4000-8000-0000000000c3"
#: Viewer of FINANCE whose assignment expires one second after T0.
EXPIRED = "10000000-0000-4000-8000-0000000000c4"
#: Viewer whose only assignment names a Government domain (clipped by derivation).
WRONG_CLOUD = "10000000-0000-4000-8000-0000000000c5"
#: A second CI principal, for the per-principal limiter.
CI_APP_2 = "10000000-0000-4000-8000-0000000000c6"

TRIAGE = agent_id("triage-bot")
TRIAGE_V2 = f"{NS}:foundry:agent_version:triage-bot/v2"
OPS_AGENT = agent_id("ops-bot")
OPS_V1 = f"{NS}:foundry:agent_version:ops-bot/v1"
GHOST = f"{NS}:foundry:agent_version:ghost-bot/v1"
HASH_A = "sha256:" + "a" * 64
HASH_B = "sha256:" + "b" * 64


def version_doc(entity_id: str, agent: str, domain: str = FINANCE, **patch: Any) -> dict:
    raw = json.loads(
        (_EXAMPLES / "valid" / "agent_version.approved.json").read_text(encoding="utf-8")
    )
    raw.update(
        id=entity_id,
        domain_id=domain,
        agent_id=agent,
        semver="2.0.0",
        config_hash=HASH_A,
        attributes=None,
    )
    raw.update(patch)
    return raw


def _app_policy(object_id: str, *roles: Any) -> PrincipalPolicy:
    pid = pseudonymizer().principal_id(
        cloud=CloudName.COMMERCIAL,
        customer_id=CUSTOMER,
        tenant_id=TENANT,
        object_id=object_id,
        kind="service_principal",
    )
    return PrincipalPolicy(
        id=principal_document_id(pid),
        customer_id=CUSTOMER,
        principal_id=pid,
        domain_memberships=(FINANCE, OPERATIONS),
        role_assignments=roles,
        grants=(),
    )


def body(**patch: Any) -> dict[str, Any]:
    out: dict[str, Any] = {
        "schema_version": "1.0.0",
        "agent_id": None,
        "agent_version_id": TRIAGE_V2,
        "semver": None,
        "config_hash": HASH_A,
        "environment": "production",
        "pipeline": {"provider": "github_actions", "run_ref": "contoso/triage-bot/runs/42"},
    }
    out.update(patch)
    return out


@dataclass
class CheckWorld:
    world: World
    denials: RecordingDenials
    violations: InMemoryViolationReader
    risk: InMemoryRiskReader
    plane: GovCheckPlane

    @property
    def client(self) -> Any:
        return self.world.h.client

    def post(self, who: str | None, payload: Any = None, **kw: Any) -> Any:
        headers = {**(self.world.h.auth(who, idtyp="app") if who else {}), **kw.pop("headers", {})}
        if "content" in kw:
            return self.client.post(PATH, headers=headers, **kw)
        return self.client.post(PATH, json=body() if payload is None else payload, headers=headers)

    def records(self, chain: str) -> list[Any]:
        return self.world.records(chain)


def build(*, rate: int = 60, burst: int = 20, settings: CheckSettings | None = None) -> CheckWorld:
    world = make_world()
    h = world.h
    for p in (
        _app_policy(CI_APP, role(Role.VIEWER, FINANCE)),
        _app_policy(CI_APP_2, role(Role.VIEWER, FINANCE)),
        policy(OPS_VIEWER, role(Role.VIEWER, OPERATIONS)),
        policy(NO_ROLE),
        policy(EXPIRED, role(Role.VIEWER, FINANCE, expires_in=1)),
        policy(WRONG_CLOUD, role(Role.VIEWER, GOV_FINANCE), memberships=(GOV_FINANCE,)),
    ):
        h.repo.put_principal(p)
    denials = RecordingDenials()
    configure_authz(
        h.app,
        authenticator=h.validator,
        scope_source=h.deriver,
        clock=h.clock,
        denial_recorder=denials,
    )
    world.seed(
        agent_doc("triage-bot", FINANCE),
        version_doc(TRIAGE_V2, TRIAGE),
        agent_doc("ops-bot", OPERATIONS),
        version_doc(OPS_V1, OPS_AGENT, OPERATIONS),
    )
    violations = InMemoryViolationReader()
    risk = InMemoryRiskReader()
    checker = RegistrationChecker(
        CatalogRepositoryReader(world.repo),
        settings=settings,
        approvals=InMemoryApprovalReader(),
        violations=violations,
        risk=risk,
    )
    plane = GovCheckPlane(
        checker=checker,
        limiter=GovCheckRateLimiter(rate, burst, clock=h.clock),
        clock=world.now,
    )
    configure_governance_checks(h.app, plane)
    return CheckWorld(world, denials, violations, risk, plane)
