"""ABAC negative suite for the lifecycle routes the admin page uses and the residency report
(PRP-83 item 6).

Every route refuses, per dimension, with a recorded denial and no stored job, hold or domain:

=================================  ==========================================================
Dimension                          Expected refusal
=================================  ==========================================================
no role (viewer, analyst, steward) 403 ``permission_missing``
security auditor                   403 (holds neither ``lifecycle.manage`` nor ``config.manage``)
ordinary domain admin              403 ``customer_scope_required``
expired control-domain admin       403 ``permission_missing``
no token                           401
other customer                     401 (token)
invalid body or unknown id         403 first: authorization runs before validation or lookup
=================================  ==========================================================
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import pytest
from neurosphere_api.admin.platform import PlatformAdminPlane, configure_admin_platform
from neurosphere_api.lifecycle.state import LifecycleApiState
from neurosphere_core.admin import InMemoryAdminConfigRepository
from neurosphere_core.admin.platform import (
    BudgetAdmin,
    DomainAdmin,
    DomainRegistry,
    PlatformAdmin,
    PriceSheetAdmin,
    ReviewPolicyAdmin,
)
from neurosphere_core.auth.scope import (
    PolicyRoleAssignment,
    PrincipalPolicy,
    Role,
    customer_control_domain_id,
    principal_document_id,
)
from neurosphere_core.lifecycle.jobs import InMemoryJobStore
from neurosphere_core.lifecycle.memory import InMemoryHoldRegistry, InMemoryRequestQueue
from neurosphere_core.lifecycle.policy import UNSET
from neurosphere_core.pricing import InMemoryPriceSnapshotStore
from neurosphere_core.residency import ApprovedRegions

from .test_admin_identity import pid_of
from .world import AUDIENCE, Deployment, Who, World, at, dev_issuer, domain_id, run

LIFECYCLE = "/api/v1/lifecycle"
RESIDENCY = "/api/v1/admin/platform/residency"
FIN = "finance"
CONTROL_ADMIN_OID = "a1b2c3d4-0000-4000-8000-00000000c301"
EXPIRED_CONTROL_OID = "a1b2c3d4-0000-4000-8000-00000000e301"
ADMIN = Who("contoso", FIN, Role.ADMIN)
DENIED_ROLES = (Role.VIEWER, Role.ANALYST, Role.DOMAIN_STEWARD, Role.SECURITY_AUDITOR)
TARGET = {"target_kind": "catalog", "container": "records", "record_id": "r-1"}


def _bearer(dep: Deployment, object_id: str) -> dict[str, str]:
    token = dev_issuer(dep.customer).mint(audience=AUDIENCE, object_id=object_id, now=dep.clock.now)
    return {"Authorization": f"Bearer {token}"}


def _seed(dep: Deployment, object_id: str, *, expires_in: float) -> None:
    fin = domain_id(dep.customer, FIN)
    control = customer_control_domain_id("commercial", dep.customer)
    principal = pid_of(object_id, dep.customer)
    dep.repo.put_principal(
        PrincipalPolicy(
            id=principal_document_id(principal),
            customer_id=dep.customer,
            principal_id=principal,
            domain_memberships=(fin, control),
            role_assignments=(
                PolicyRoleAssignment(
                    assignment_id="ra-seeded",
                    role=Role.ADMIN,
                    domain_ids=(fin, control),
                    expires_at=at(expires_in),
                ),
            ),
        )
    )


@dataclass
class Plane:
    lifecycle: LifecycleApiState
    repository: InMemoryAdminConfigRepository


@pytest.fixture
def lworld(world: World) -> tuple[World, dict[str, Plane]]:
    planes: dict[str, Plane] = {}
    for name, dep in world.deployments.items():
        repository = InMemoryAdminConfigRepository(cloud="commercial")
        registry = DomainRegistry(repository)
        admin = PlatformAdmin(
            domains=DomainAdmin(repository, cloud="commercial", residency=ApprovedRegions()),
            registry=registry,
            budgets=BudgetAdmin(repository, registry),
            price_sheets=PriceSheetAdmin(InMemoryPriceSnapshotStore(), cloud="commercial"),
            review_policy=ReviewPolicyAdmin(repository),
        )
        configure_admin_platform(
            dep.app, PlatformAdminPlane(admin=admin, audit=lambda dep=dep: dep.audit_repo)
        )
        state = LifecycleApiState(
            jobs=InMemoryJobStore(),
            holds=InMemoryHoldRegistry(),
            queue=InMemoryRequestQueue(),
            audit=dep.audit_repo,
            mode="dry_run",
            policy=UNSET,
            clock=lambda: at(0),
        )
        dep.app.state.lifecycle = state
        planes[name] = Plane(state, repository)
        _seed(dep, CONTROL_ADMIN_OID, expires_in=7 * 24 * 3600)
        _seed(dep, EXPIRED_CONTROL_OID, expires_in=10)
    return world, planes


@dataclass(frozen=True)
class Route:
    name: str
    method: str
    path: str
    json: Callable[[], dict[str, Any] | None]
    #: Permission that gates it (documentation of the matrix, not asserted separately).
    needs: str


ROUTES: tuple[Route, ...] = (
    Route("status", "GET", f"{LIFECYCLE}/status", lambda: None, "lifecycle.manage"),
    Route("holds-list", "GET", f"{LIFECYCLE}/holds", lambda: None, "lifecycle.manage"),
    Route(
        "holds-place",
        "POST",
        f"{LIFECYCLE}/holds",
        lambda: {"reason_code": "litigation", "data_class": "interaction_content"},
        "lifecycle.manage",
    ),
    Route("holds-release", "DELETE", f"{LIFECYCLE}/holds/h-1", lambda: None, "lifecycle.manage"),
    Route("requests-list", "GET", f"{LIFECYCLE}/requests", lambda: None, "lifecycle.manage"),
    Route(
        "requests-submit",
        "POST",
        f"{LIFECYCLE}/requests",
        lambda: {"action": "delete", "target": TARGET, "dry_run": True},
        "lifecycle.manage",
    ),
    Route("requests-get", "GET", f"{LIFECYCLE}/requests/r-1", lambda: None, "lifecycle.manage"),
    Route("residency", "GET", RESIDENCY, lambda: None, "config.manage"),
)


def _call(dep: Deployment, route: Route, headers: dict[str, str]) -> Any:
    return dep.client.request(route.method, route.path, headers=headers, json=route.json())


def _stored(plane: Plane) -> int:
    jobs = len(run(plane.lifecycle.jobs.list(limit=100)))
    holds = len(run(plane.lifecycle.holds.active()))
    domains = len(run(plane.repository.list_by_kind("contoso", "domain", include_retired=True)))
    return jobs + holds + domains


def _reasons(dep: Deployment) -> list[str]:
    return [a.reason for a in dep.recorder.attempts]


@pytest.mark.parametrize("route", ROUTES, ids=lambda r: r.name)
@pytest.mark.parametrize("role", DENIED_ROLES, ids=lambda r: r.value)
def test_roles_without_the_permission_are_denied(
    lworld: tuple[World, dict[str, Plane]], route: Route, role: Role
) -> None:
    world, planes = lworld
    dep = world["contoso"]
    response = _call(dep, route, dep.bearer(Who("contoso", FIN, role)))
    assert response.status_code == 403, response.text
    assert _reasons(dep), "a denial record is written"
    assert _stored(planes["contoso"]) == 0


@pytest.mark.parametrize("route", ROUTES, ids=lambda r: r.name)
def test_ordinary_domain_admin_needs_customer_scope(
    lworld: tuple[World, dict[str, Plane]], route: Route
) -> None:
    world, planes = lworld
    dep = world["contoso"]
    response = _call(dep, route, dep.bearer(ADMIN))
    assert response.status_code == 403, response.text
    assert response.json()["reason"] == "customer_scope_required"
    assert _stored(planes["contoso"]) == 0


@pytest.mark.parametrize("route", ROUTES, ids=lambda r: r.name)
def test_expired_control_domain_admin_is_denied(
    lworld: tuple[World, dict[str, Plane]], route: Route
) -> None:
    world, planes = lworld
    dep = world["contoso"]
    world.clock.advance(11)
    response = _call(dep, route, _bearer(dep, EXPIRED_CONTROL_OID))
    assert response.status_code == 403, response.text
    assert response.json()["reason"] == "permission_missing"
    assert _stored(planes["contoso"]) == 0


@pytest.mark.parametrize("route", ROUTES, ids=lambda r: r.name)
def test_no_token_is_401(lworld: tuple[World, dict[str, Plane]], route: Route) -> None:
    world, _ = lworld
    assert _call(world["contoso"], route, {}).status_code == 401


@pytest.mark.parametrize("route", ROUTES, ids=lambda r: r.name)
def test_other_customer_token_is_not_accepted(
    lworld: tuple[World, dict[str, Plane]], route: Route
) -> None:
    world, planes = lworld
    contoso, fabrikam = world["contoso"], world["fabrikam"]
    assert _call(fabrikam, route, _bearer(contoso, CONTROL_ADMIN_OID)).status_code == 401
    assert _stored(planes["fabrikam"]) == 0


def test_authorization_runs_before_validation_and_lookup(
    lworld: tuple[World, dict[str, Plane]],
) -> None:
    world, planes = lworld
    dep = world["contoso"]
    headers = dep.bearer(Who("contoso", FIN, Role.VIEWER))
    bad_body = dep.client.post(f"{LIFECYCLE}/requests", headers=headers, json={"action": "nope"})
    no_selector = dep.client.post(
        f"{LIFECYCLE}/holds", headers=headers, json={"reason_code": "litigation"}
    )
    unknown_hold = dep.client.delete(f"{LIFECYCLE}/holds/does-not-exist", headers=headers)
    unknown_request = dep.client.get(f"{LIFECYCLE}/requests/does-not-exist", headers=headers)
    assert [r.status_code for r in (bad_body, no_selector, unknown_hold, unknown_request)] == [
        403,
        403,
        403,
        403,
    ]
    assert _stored(planes["contoso"]) == 0


def test_customer_level_admin_is_allowed_and_a_request_is_audited(
    lworld: tuple[World, dict[str, Plane]],
) -> None:
    world, planes = lworld
    dep = world["contoso"]
    headers = _bearer(dep, CONTROL_ADMIN_OID)
    assert dep.client.get(f"{LIFECYCLE}/status", headers=headers).status_code == 200
    placed = dep.client.post(
        f"{LIFECYCLE}/holds",
        headers=headers,
        json={"reason_code": "litigation", "data_class": "interaction_content"},
    )
    assert placed.status_code == 201, placed.text
    submitted = dep.client.post(
        f"{LIFECYCLE}/requests",
        headers=headers,
        json={"action": "erase_subject", "subject_id": "synthetic-subject", "dry_run": True},
    )
    assert submitted.status_code == 202, submitted.text
    listed = dep.client.get(f"{LIFECYCLE}/requests", headers=headers)
    assert "synthetic-subject" not in listed.text
    assert dep.client.get(RESIDENCY, headers=headers).status_code == 200
    assert _stored(planes["contoso"]) == 2


def test_one_customers_holds_never_appear_to_another(
    lworld: tuple[World, dict[str, Plane]],
) -> None:
    world, _ = lworld
    contoso, fabrikam = world["contoso"], world["fabrikam"]
    mine = _bearer(contoso, CONTROL_ADMIN_OID)
    theirs = _bearer(fabrikam, CONTROL_ADMIN_OID)
    assert (
        contoso.client.post(
            f"{LIFECYCLE}/holds", headers=mine, json={"reason_code": "x", "data_class": "telemetry"}
        ).status_code
        == 201
    )
    assert fabrikam.client.get(f"{LIFECYCLE}/holds", headers=theirs).json() == []
