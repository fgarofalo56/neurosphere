"""ABAC negative suite for the budget status and cut-off proposal routes (PRP-115 items 3 and 5).

=====================================  ===========================================================
Dimension                              Expected result
=====================================  ===========================================================
no token                               401
data.read in another domain            the list omits that domain's budgets; a status read is 404
                                       ``budget_not_found`` (the answer for an unknown id) and a
                                       denial is recorded
data.read in the budget's domain       200, the budgets of that domain only
no action.propose (any domain)         403 on the proposal (denial recorded)
any write method on the read routes    404 or 405
=====================================  ===========================================================

Proposing from another domain (404 budget_not_found) is pinned in
services/api/tests/finops_budgets_api.
"""

from __future__ import annotations

from typing import Any

import pytest
from neurosphere_api.admin.platform import PlatformAdminPlane, configure_admin_platform
from neurosphere_core.admin import InMemoryAdminConfigRepository
from neurosphere_core.admin.platform import PlatformAdmin
from neurosphere_core.admin.platform.budgets import BudgetAdmin
from neurosphere_core.admin.platform.domains import DomainRegistry
from neurosphere_core.auth.scope import Role
from neurosphere_core.ledger import InMemoryLedgerStore

from .world import Deployment, Who, World, domain_id, principal_id_for, run

BASE = "/api/v1/finops/budgets"
FIN = domain_id("contoso", "finance")
OPS = domain_id("contoso", "operations")
READERS = (Role.VIEWER, Role.ANALYST, Role.DOMAIN_STEWARD, Role.ADMIN)
NO_PROPOSE = (Role.VIEWER, Role.SECURITY_AUDITOR)
PROPOSAL = {
    "grant_id": "commercial:contoso:catalog:grant:team-chat",
    "reduction_percent": 20,
    "idempotency_key": "idem-2026-10-20-authz-0001",
}


def _budget(budget_id: str, domain: str) -> dict[str, Any]:
    return {
        "schema_version": "1.0.0",
        "budget_id": budget_id,
        "domain_id": domain,
        "period": "monthly",
        "amount": "1000",
        "currency": "USD",
        "thresholds_percent": [50, 80, 100],
    }


@pytest.fixture
def bworld(world: World) -> World:
    seeder = principal_id_for(Who("contoso", "finance", Role.ADMIN))
    for dep in world.deployments.values():
        repository = InMemoryAdminConfigRepository(cloud="commercial")
        registry = DomainRegistry(repository)
        admin = PlatformAdmin(
            domains=None,  # type: ignore[arg-type]
            registry=registry,
            budgets=BudgetAdmin(repository, registry),
            price_sheets=None,  # type: ignore[arg-type]
            review_policy=None,  # type: ignore[arg-type]
        )
        configure_admin_platform(
            dep.app, PlatformAdminPlane(admin=admin, audit=lambda dep=dep: dep.audit_repo)
        )
        dep.app.state.ledger_store = InMemoryLedgerStore()
        for budget_id, domain in (("fin-monthly", FIN), ("ops-monthly", OPS)):
            run(
                repository.create(
                    "contoso", "budget", budget_id, _budget(budget_id, domain), updated_by=seeder
                )
            )
    return world


def _ids(response: Any) -> list[str]:
    return [item["budget_id"] for item in response.json()["items"]]


def test_no_token_is_401(bworld: World) -> None:
    dep = bworld["contoso"]
    assert dep.client.get(BASE).status_code == 401
    assert dep.client.get(f"{BASE}/fin-monthly/status").status_code == 401
    assert dep.client.post(f"{BASE}/fin-monthly/cutoff-proposal", json=PROPOSAL).status_code == 401


@pytest.mark.parametrize("role", READERS, ids=lambda r: r.value)
@pytest.mark.parametrize("home,other", [("finance", "ops"), ("operations", "fin")])
def test_a_reader_sees_only_their_domain(bworld: World, role: Role, home: str, other: str) -> None:
    dep: Deployment = bworld["contoso"]
    headers = dep.bearer(Who("contoso", home, role))
    mine, theirs = (
        ("fin-monthly", "ops-monthly") if home == "finance" else ("ops-monthly", "fin-monthly")
    )
    listed = dep.client.get(BASE, headers=headers)
    assert listed.status_code == 200, listed.text
    assert _ids(listed) == [mine]
    assert dep.client.get(f"{BASE}/{mine}/status", headers=headers).status_code == 200
    before = len(dep.recorder.attempts)
    denied = dep.client.get(f"{BASE}/{theirs}/status", headers=headers)
    unknown = dep.client.get(f"{BASE}/no-such/status", headers=headers)
    assert denied.status_code == unknown.status_code == 404
    assert denied.json()["reason"] == unknown.json()["reason"] == "budget_not_found"
    assert len(dep.recorder.attempts) == before + 1, "the denial was not recorded"


@pytest.mark.parametrize("role", NO_PROPOSE, ids=lambda r: r.value)
def test_no_action_propose_is_403_on_the_proposal(bworld: World, role: Role) -> None:
    dep = bworld["contoso"]
    headers = dep.bearer(Who("contoso", "finance", role))
    before = len(dep.recorder.attempts)
    response = dep.client.post(
        f"{BASE}/fin-monthly/cutoff-proposal", headers=headers, json=PROPOSAL
    )
    assert response.status_code == 403, response.text
    assert len(dep.recorder.attempts) == before + 1


def test_the_auditor_role_holds_no_data_read_and_gets_403(bworld: World) -> None:
    dep = bworld["contoso"]
    headers = dep.bearer(Who("contoso", "finance", Role.SECURITY_AUDITOR))
    assert dep.client.get(BASE, headers=headers).status_code == 403
    assert dep.client.get(f"{BASE}/fin-monthly/status", headers=headers).status_code == 403


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
def test_the_read_routes_have_no_write_method(bworld: World, method: str) -> None:
    dep = bworld["contoso"]
    headers = dep.bearer(Who("contoso", "finance", Role.ADMIN))
    for path in (BASE, f"{BASE}/fin-monthly/status"):
        response = dep.client.request(method, path, headers=headers, json={})
        assert response.status_code in (404, 405), f"{method} {path}: {response.status_code}"
