"""Privileged roles (C7): Admin and Auditor have no bypass; a scoped grant opens one resource."""

import pytest
from neurosphere_core.auth.scope import (
    PRIVILEGED_ROLES,
    ROLE_PERMISSIONS,
    Permission,
    PolicyGrant,
    PolicyRoleAssignment,
    Role,
)
from neurosphere_core.scope import IdentityScope
from pydantic import ValidationError

from .cases import (
    ADMIN_C_FIN,
    API_CASES,
    EXPORT_CASES,
    SEARCH_CASES,
    ApiCase,
    ExportCase,
    ScenarioCase,
    SearchCase,
    scenario_cases,
)
from .executors import (
    run_api_case,
    run_cache_scenario,
    run_export_case,
    run_priv_api_scenario,
    run_push_scenario,
    run_search_case,
)
from .world import Who, World, at, build_world, domain_id, make_grant

PRIV_API = [c for c in API_CASES if ".priv." in c.id]
PRIV_SEARCH = [c for c in SEARCH_CASES if ".priv." in c.id]
PRIV_EXPORT = [c for c in EXPORT_CASES if ".priv." in c.id]
PRIV_API_SCENARIOS = [c for c in scenario_cases("api") if ".priv." in c.id]
PRIV_CACHE = [c for c in scenario_cases("cache") if ".priv." in c.id]
PRIV_PUSH = [c for c in scenario_cases("push") if ".priv." in c.id]


def _world(request: pytest.FixtureRequest, name: str) -> World:
    world = request.getfixturevalue("ro_world" if name == "ro" else "grant_world")
    assert isinstance(world, World)
    return world


@pytest.mark.parametrize("case", PRIV_API, ids=lambda c: c.id)
def test_priv_api(request: pytest.FixtureRequest, case: ApiCase) -> None:
    run_api_case(_world(request, case.world), case)


@pytest.mark.parametrize("case", PRIV_API_SCENARIOS, ids=lambda c: c.id)
def test_priv_api_scenarios(case: ScenarioCase) -> None:
    run_priv_api_scenario(case)


@pytest.mark.parametrize("case", PRIV_SEARCH, ids=lambda c: c.id)
def test_priv_search(request: pytest.FixtureRequest, case: SearchCase) -> None:
    run_search_case(_world(request, case.world), case)


@pytest.mark.parametrize("case", PRIV_EXPORT, ids=lambda c: c.id)
def test_priv_export(request: pytest.FixtureRequest, case: ExportCase) -> None:
    run_export_case(_world(request, case.world), case)


@pytest.mark.parametrize("case", PRIV_CACHE, ids=lambda c: c.id)
def test_priv_cache(ro_world: World, scopes: dict[Who, IdentityScope], case: ScenarioCase) -> None:
    run_cache_scenario(ro_world, scopes, case)


@pytest.mark.parametrize("case", PRIV_PUSH, ids=lambda c: c.id)
def test_priv_push(ro_world: World, scopes: dict[Who, IdentityScope], case: ScenarioCase) -> None:
    run_push_scenario(ro_world, scopes, case)


# ------------------------------------------------------------------ structural (no bypass)


def test_no_role_holds_every_permission() -> None:
    everything = set(Permission)
    for role, permissions in ROLE_PERMISSIONS.items():
        assert set(permissions) != everything, f"{role} is a superuser"


def test_admin_and_auditor_are_disjoint_in_the_sensitive_directions() -> None:
    admin, auditor = ROLE_PERMISSIONS[Role.ADMIN], ROLE_PERMISSIONS[Role.SECURITY_AUDITOR]
    assert Permission.DATA_EXPORT not in admin
    assert Permission.AUDIT_READ not in admin and Permission.EVIDENCE_READ not in admin
    assert Permission.DATA_READ not in auditor and Permission.DATA_EXPORT not in auditor
    # PRP-105 GD-21: governance policy state is the one thing both read (no data, no audit);
    # PRP-127 adds the risk register, the customer's own records (no data, no audit).
    assert admin & auditor == {Permission.GOVPOLICY_READ, Permission.RISK_READ}
    # PRP-132 GD-24: managing incidents is the steward's, never Admin's or the auditor's.
    assert Permission.INCIDENT_MANAGE not in admin and Permission.INCIDENT_MANAGE not in auditor
    # PRP-130: campaigns are managed per domain by steward or admin; the auditor only reads
    # their evidence.
    assert Permission.ATTESTATION_MANAGE in admin and Permission.ATTESTATION_MANAGE not in auditor


@pytest.mark.parametrize("role", [Role.ADMIN, Role.SECURITY_AUDITOR, Role.INTERACTION_INVESTIGATOR])
def test_privileged_assignments_must_be_time_bound(role: Role) -> None:
    dom = domain_id("contoso", "finance")
    with pytest.raises(ValidationError):
        PolicyRoleAssignment(assignment_id="ra-x", role=role, domain_ids=(dom,))
    ok = PolicyRoleAssignment(assignment_id="ra-x", role=role, domain_ids=(dom,), expires_at=at(60))
    assert ok.expires_at is not None


def test_grants_must_name_one_resource_carry_a_reason_and_expire() -> None:
    base = {
        "grant_id": "g-1",
        "resource_id": "commercial:contoso:catalog:agent:finance-triage-1",
        "permissions": ["read"],
        "expires_at": at(60),
        "reason": "incident review INC-42",
    }
    assert PolicyGrant.model_validate(base)
    for missing in ("expires_at", "reason", "resource_id"):
        broken = {k: v for k, v in base.items() if k != missing}
        with pytest.raises(ValidationError):
            PolicyGrant.model_validate(broken)
    for wildcard in ("*", "commercial:contoso:catalog:agent:*"):
        with pytest.raises(ValidationError):
            PolicyGrant.model_validate({**base, "resource_id": wildcard})


def test_a_grant_naming_a_domain_does_not_open_the_domain() -> None:
    """The policy model accepts a domain id as a grant target; derivation must drop it."""
    ops = domain_id("contoso", "operations")
    world = build_world(grants={ADMIN_C_FIN: (make_grant(ops, "read"),)})
    dep = world["contoso"]
    scope = dep.scope(ADMIN_C_FIN)
    assert scope.to_contract().allowed_resources == []
    response = dep.client.get(f"/d/domains/{ops}/items", headers=dep.bearer(ADMIN_C_FIN))
    assert response.status_code == 403
    assert response.json()["reason"] == "target_out_of_scope"


def test_interaction_content_permissions_stay_on_the_investigator() -> None:
    """PRP-104 GD-2: only the privileged investigator reads or exports captured content."""
    content = {Permission.INTERACTION_READ, Permission.INTERACTION_EXPORT}
    assert ROLE_PERMISSIONS[Role.INTERACTION_INVESTIGATOR] == content
    assert Role.INTERACTION_INVESTIGATOR in PRIVILEGED_ROLES
    for role, permissions in ROLE_PERMISSIONS.items():
        if role is not Role.INTERACTION_INVESTIGATOR:
            assert not content & permissions, f"{role} holds an interaction content permission"


def test_prp65_permissions_stay_on_their_one_privileged_role() -> None:
    """audit.export is Auditor only and lifecycle.manage Admin only (PRP-65); no role gains more."""
    admin, auditor = ROLE_PERMISSIONS[Role.ADMIN], ROLE_PERMISSIONS[Role.SECURITY_AUDITOR]
    assert Permission.AUDIT_EXPORT in auditor and Permission.AUDIT_EXPORT not in admin
    assert Permission.LIFECYCLE_MANAGE in admin and Permission.LIFECYCLE_MANAGE not in auditor
    for role, permissions in ROLE_PERMISSIONS.items():
        if role not in (Role.ADMIN, Role.SECURITY_AUDITOR):
            assert not {Permission.AUDIT_EXPORT, Permission.LIFECYCLE_MANAGE} & permissions


def test_ordinary_domain_admin_is_never_deployment_scoped(ro_world: World) -> None:
    """PRP-48 item 3 (#114): Admin in an ordinary domain holds no deployment-wide authority."""
    from neurosphere_core.auth.scope import permits_customer_wide

    scope = ro_world["contoso"].scope(ADMIN_C_FIN)
    now = ro_world.clock.dt()
    for permission in (Permission.CONFIG_MANAGE, Permission.POLICY_MANAGE):
        assert permits_customer_wide(scope, permission, now=now) is False
