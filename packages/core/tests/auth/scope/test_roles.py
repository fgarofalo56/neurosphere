"""Fixed six roles, documented permission sets, no bypass, privileged roles scoped and timed."""

from __future__ import annotations

import typing

import pytest
from neurosphere_contracts.scope.v1.identity_scope import RoleAssignment
from neurosphere_core.auth.scope import (
    GRANT_PERMISSIONS,
    PRIVILEGED_ROLES,
    ROLE_PERMISSIONS,
    Permission,
    PolicyRoleAssignment,
    Role,
    domains_with_permission,
    permits,
    role_permissions,
)
from pydantic import ValidationError

from .scope_helpers import (
    FINANCE,
    GOV_FINANCE,
    HR,
    OPERATIONS,
    OTHER_CUSTOMER_FINANCE,
    FakeClock,
    at,
    make_claims,
    make_deriver,
    make_repo,
    principal_policy,
    role,
)

P = Permission

EXPECTED = {
    Role.VIEWER: {
        P.DATA_READ,
        P.GRANT_READ,
        P.GOVPOLICY_READ,
        P.RISK_READ,
        P.REGISTRATION_CHECK,  # PRP-129 GD-45: read-class roles, no CI role
    },
    Role.ANALYST: {
        P.DATA_READ,
        P.GRANT_READ,
        P.GOVPOLICY_READ,
        P.DATA_EXPORT,
        P.REPORT_CREATE,
        P.ACTION_PROPOSE,
        P.RISK_READ,  # PRP-127 clarification 8
        P.REGISTRATION_CHECK,  # PRP-129 GD-45
    },
    Role.DOMAIN_STEWARD: {
        P.DATA_READ,
        P.GRANT_READ,
        P.GOVPOLICY_READ,
        P.DATA_EXPORT,
        P.REPORT_CREATE,
        P.ACTION_PROPOSE,
        P.CATALOG_CURATE,
        P.ACTION_APPROVE,
        P.ACTION_EXECUTE,
        P.GRANT_WRITE,
        P.GOVPOLICY_MANAGE,  # PRP-105 GD-21
        P.RISK_READ,  # PRP-127 clarification 8
        P.RISK_MANAGE,
        P.INCIDENT_MANAGE,  # PRP-132 clarification 5 (GD-24: steward only)
        P.REGISTRATION_CHECK,  # PRP-129 GD-45
        P.ATTESTATION_MANAGE,  # PRP-130 clarification 6
    },
    Role.ADMIN: {
        P.DATA_READ,
        P.CONFIG_MANAGE,
        P.POLICY_MANAGE,
        P.REVOCATION_MANAGE,
        P.GRANT_READ,
        P.GRANT_WRITE,
        P.LIFECYCLE_MANAGE,  # PRP-65 clarification 9
        P.GOVPOLICY_READ,  # PRP-105 GD-21
        P.GOVPOLICY_MANAGE,
        P.RISK_READ,  # PRP-127 clarification 8: admin drafts, a steward reviews
        P.RISK_MANAGE,
        P.REGISTRATION_CHECK,  # PRP-129 GD-45
        P.ATTESTATION_MANAGE,  # PRP-130 clarification 6
    },
    Role.SECURITY_AUDITOR: {
        P.AUDIT_READ,
        P.AUDIT_EXPORT,  # PRP-65 clarification 8: auditor only, Admin never reads audit
        P.EVIDENCE_READ,
        P.GOVPOLICY_READ,  # PRP-105 GD-21: auditors read governance policy state
        P.RISK_READ,  # PRP-127 clarification 8
    },
    # PRP-104 GD-2: exactly the two content permissions, held by no other role.
    Role.INTERACTION_INVESTIGATOR: {P.INTERACTION_READ, P.INTERACTION_EXPORT},
}
CONTENT = {P.INTERACTION_READ, P.INTERACTION_EXPORT}
# Held by Admin and Domain Steward alike (PRP-33 item 5), so not an admin-only permission.
SHARED_ADMIN_STEWARD = {P.GRANT_WRITE, P.GOVPOLICY_MANAGE, P.RISK_MANAGE, P.ATTESTATION_MANAGE}


@pytest.mark.parametrize("role_", list(Role))
def test_each_role_has_exactly_the_documented_permissions(role_: Role) -> None:
    assert role_permissions(role_) == EXPECTED[role_]
    assert ROLE_PERMISSIONS[role_] == EXPECTED[role_]


def test_role_set_is_closed_and_matches_contract() -> None:
    contract_roles = set(
        typing.get_args(RoleAssignment.model_fields["role"].annotation)  # Literal members
    )
    assert {r.value for r in Role} == contract_roles
    assert len(Role) == 6
    for not_a_role in ("pro", "analyst_pro", "superuser", "owner", "god"):
        with pytest.raises(ValueError):
            role_permissions(not_a_role)


def test_analyst_pro_never_implies_admin() -> None:
    admin_only = EXPECTED[Role.ADMIN] - EXPECTED[Role.VIEWER] - SHARED_ADMIN_STEWARD
    assert admin_only == {
        P.CONFIG_MANAGE,
        P.POLICY_MANAGE,
        P.REVOCATION_MANAGE,
        P.LIFECYCLE_MANAGE,
    }
    assert not role_permissions(Role.ANALYST) & admin_only
    assert not role_permissions(Role.ANALYST) & SHARED_ADMIN_STEWARD
    assert not role_permissions(Role.DOMAIN_STEWARD) & admin_only


def test_grant_permissions_follow_the_catalog_grant_mapping() -> None:
    """grant.read for every data-reading role; grant.write only for Steward and Admin."""
    readers = {r for r in Role if P.GRANT_READ in role_permissions(r)}
    writers = {r for r in Role if P.GRANT_WRITE in role_permissions(r)}
    assert readers == {Role.VIEWER, Role.ANALYST, Role.DOMAIN_STEWARD, Role.ADMIN}
    assert writers == {Role.DOMAIN_STEWARD, Role.ADMIN}
    assert not {P.GRANT_READ, P.GRANT_WRITE} & role_permissions(Role.SECURITY_AUDITOR)
    assert (P.GRANT_READ.value, P.GRANT_WRITE.value) == ("grant.read", "grant.write")
    # Unrelated to resource-scoped grants: no GRANT_PERMISSIONS entry maps to grant.*.
    assert not {P.GRANT_READ, P.GRANT_WRITE} & set(GRANT_PERMISSIONS.values())


async def test_grant_write_is_scoped_to_the_steward_domains() -> None:
    policy = principal_policy(
        memberships=(FINANCE, OPERATIONS),
        roles=(role(Role.DOMAIN_STEWARD, FINANCE), role(Role.VIEWER, OPERATIONS)),
    )
    scope = await make_deriver(make_repo(policy)).from_verified_claims(make_claims())
    now = at(0)
    assert permits(scope, P.GRANT_WRITE, domain_id=FINANCE, now=now)
    assert permits(scope, P.GRANT_READ, domain_id=OPERATIONS, now=now)
    assert not permits(scope, P.GRANT_WRITE, domain_id=OPERATIONS, now=now)
    for other in (HR, OTHER_CUSTOMER_FINANCE, GOV_FINANCE):
        assert not permits(scope, P.GRANT_READ, domain_id=other, now=now)
        assert not permits(scope, P.GRANT_WRITE, domain_id=other, now=now)


def test_auditor_has_no_data_permissions() -> None:
    auditor = role_permissions(Role.SECURITY_AUDITOR)
    assert not {p for p in auditor if p.value.startswith(("data.", "action.", "report."))}
    assert P.DATA_READ not in auditor


def test_no_bypass_permission_or_all_powerful_role_exists() -> None:
    every = set(Permission)
    for value in (p.value for p in Permission):
        assert not any(tok in value for tok in ("*", "all", "bypass", "super", "god", "root"))
    for role_ in Role:
        assert role_permissions(role_) != every
    assert not {P.AUDIT_READ, P.EVIDENCE_READ} & role_permissions(Role.ADMIN)
    assert P.AUDIT_EXPORT not in role_permissions(Role.ADMIN)
    assert not {P.ACTION_APPROVE, P.ACTION_EXECUTE} & role_permissions(Role.ADMIN)


@pytest.mark.parametrize("role_", sorted(PRIVILEGED_ROLES))
def test_privileged_assignment_without_expiry_is_rejected(role_: Role) -> None:
    with pytest.raises(ValidationError):
        PolicyRoleAssignment(assignment_id="ra-1", role=role_, domain_ids=(FINANCE,))


def test_role_assignment_requires_a_domain() -> None:
    with pytest.raises(ValidationError):
        PolicyRoleAssignment(assignment_id="ra-1", role=Role.VIEWER, domain_ids=())


async def test_auditor_scope_reads_audit_but_no_domain_data() -> None:
    policy = principal_policy(roles=(role(Role.SECURITY_AUDITOR, FINANCE, expires_in=900),))
    scope = await make_deriver(make_repo(policy)).from_verified_claims(make_claims())
    now = at(0)
    assert scope.allowed_domains == ()
    assert permits(scope, P.AUDIT_READ, domain_id=FINANCE, now=now)
    assert not permits(scope, P.DATA_READ, domain_id=FINANCE, now=now)
    assert domains_with_permission(scope, P.DATA_READ, now=now) == frozenset()


async def test_admin_is_scoped_to_its_domains() -> None:
    policy = principal_policy(
        memberships=(FINANCE, OPERATIONS), roles=(role(Role.ADMIN, OPERATIONS, expires_in=900),)
    )
    scope = await make_deriver(make_repo(policy)).from_verified_claims(make_claims())
    now = at(0)
    assert permits(scope, P.CONFIG_MANAGE, domain_id=OPERATIONS, now=now)
    for other in (FINANCE, HR, OTHER_CUSTOMER_FINANCE, GOV_FINANCE):
        assert not permits(scope, P.CONFIG_MANAGE, domain_id=other, now=now)
        assert not permits(scope, P.DATA_READ, domain_id=other, now=now)
    contract = scope.to_contract()
    assert contract.roles[0].expires_at is not None


async def test_role_assignment_is_clipped_to_domain_membership() -> None:
    policy = principal_policy(
        memberships=(FINANCE,),
        roles=(role(Role.DOMAIN_STEWARD, FINANCE, HR, OTHER_CUSTOMER_FINANCE, GOV_FINANCE),),
    )
    scope = await make_deriver(make_repo(policy)).from_verified_claims(make_claims())
    assert scope.allowed_domains == (FINANCE,)
    assert [d.root for d in scope.to_contract().roles[0].domain_ids] == [FINANCE]


async def test_foreign_membership_never_widens() -> None:
    policy = principal_policy(
        memberships=(FINANCE, OTHER_CUSTOMER_FINANCE, GOV_FINANCE),
        roles=(role(Role.VIEWER, OTHER_CUSTOMER_FINANCE, GOV_FINANCE),),
    )
    scope = await make_deriver(make_repo(policy)).from_verified_claims(make_claims())
    assert scope.allowed_domains == ()
    assert scope.to_contract().roles == []


async def test_expired_role_contributes_nothing() -> None:
    clock = FakeClock()
    policy = principal_policy(
        roles=(
            role(Role.VIEWER, FINANCE, assignment_id="ra-viewer"),
            role(Role.ADMIN, OPERATIONS, expires_in=60, assignment_id="ra-admin"),
        )
    )
    deriver = make_deriver(make_repo(policy), clock=clock, policy_cache_ttl_seconds=5)
    before = await deriver.derive(make_claims())
    assert before.assignment_ids == ("ra-admin", "ra-viewer")
    assert permits(before.scope, P.CONFIG_MANAGE, domain_id=OPERATIONS, now=clock.datetime())

    clock.advance(60)
    after = await deriver.derive(make_claims())
    assert after.assignment_ids == ("ra-viewer",)
    assert after.scope.allowed_domains == (FINANCE,)
    assert not permits(after.scope, P.CONFIG_MANAGE, domain_id=OPERATIONS, now=clock.datetime())
    # A scope derived earlier stops conferring the role once its expiry passes.
    assert not permits(before.scope, P.CONFIG_MANAGE, domain_id=OPERATIONS, now=clock.datetime())


async def test_roles_union_across_assignments() -> None:
    policy = principal_policy(
        roles=(role(Role.VIEWER, FINANCE), role(Role.DOMAIN_STEWARD, OPERATIONS)),
    )
    scope = await make_deriver(make_repo(policy)).from_verified_claims(make_claims())
    now = at(0)
    assert permits(scope, P.ACTION_APPROVE, domain_id=OPERATIONS, now=now)
    assert not permits(scope, P.ACTION_APPROVE, domain_id=FINANCE, now=now)
    assert domains_with_permission(scope, P.DATA_READ, now=now) == {FINANCE, OPERATIONS}


async def test_permits_requires_a_target() -> None:
    policy = principal_policy(roles=(role(Role.VIEWER, FINANCE),))
    scope = await make_deriver(make_repo(policy)).from_verified_claims(make_claims())
    with pytest.raises(ValueError):
        permits(scope, P.DATA_READ, now=at(0))


def test_permits_refuses_non_scope_objects() -> None:
    with pytest.raises(TypeError):
        permits({"allowed_domains": [FINANCE]}, P.DATA_READ, domain_id=FINANCE, now=at(0))  # type: ignore[arg-type]


def test_prp65_permissions_have_exactly_one_holder() -> None:
    """lifecycle.manage is Admin only; audit.export is Security Auditor only (PRP-65 C8, C9)."""
    assert (P.LIFECYCLE_MANAGE.value, P.AUDIT_EXPORT.value) == ("lifecycle.manage", "audit.export")
    assert {r for r in Role if P.LIFECYCLE_MANAGE in role_permissions(r)} == {Role.ADMIN}
    assert {r for r in Role if P.AUDIT_EXPORT in role_permissions(r)} == {Role.SECURITY_AUDITOR}
    # Neither is a grant permission: a resource-scoped grant can never confer them.
    assert not {P.LIFECYCLE_MANAGE, P.AUDIT_EXPORT} & set(GRANT_PERMISSIONS.values())


def test_govpolicy_permissions_follow_gd21() -> None:
    """PRP-105 GD-21: every role but the investigator reads; Steward and Admin manage."""
    assert (P.GOVPOLICY_READ.value, P.GOVPOLICY_MANAGE.value) == (
        "govpolicy.read",
        "govpolicy.manage",
    )
    readers = {r for r in Role if P.GOVPOLICY_READ in role_permissions(r)}
    managers = {r for r in Role if P.GOVPOLICY_MANAGE in role_permissions(r)}
    assert readers == {
        Role.VIEWER,
        Role.ANALYST,
        Role.DOMAIN_STEWARD,
        Role.ADMIN,
        Role.SECURITY_AUDITOR,
    }
    assert managers == {Role.DOMAIN_STEWARD, Role.ADMIN}
    # Unrelated to the identity principal-policy permission, and never a grant permission.
    assert P.POLICY_MANAGE.value == "policy.manage"
    assert not {P.GOVPOLICY_READ, P.GOVPOLICY_MANAGE} & set(GRANT_PERMISSIONS.values())


def test_risk_permissions_follow_prp127_clarification_8() -> None:
    """PRP-127: risk.read for every role but the investigator; Steward and Admin manage."""
    assert (P.RISK_READ.value, P.RISK_MANAGE.value) == ("risk.read", "risk.manage")
    readers = {r for r in Role if P.RISK_READ in role_permissions(r)}
    managers = {r for r in Role if P.RISK_MANAGE in role_permissions(r)}
    assert readers == {
        Role.VIEWER,
        Role.ANALYST,
        Role.DOMAIN_STEWARD,
        Role.ADMIN,
        Role.SECURITY_AUDITOR,
    }
    assert managers == {Role.DOMAIN_STEWARD, Role.ADMIN}
    assert not {P.RISK_READ, P.RISK_MANAGE} & set(GRANT_PERMISSIONS.values())


def test_incident_manage_is_steward_only_prp132_gd24() -> None:
    """PRP-132 clarification 5 / GD-24: only Domain Steward manages incidents; Admin does not."""
    assert P.INCIDENT_MANAGE.value == "incident.manage"
    holders = {r for r in Role if P.INCIDENT_MANAGE in role_permissions(r)}
    assert holders == {Role.DOMAIN_STEWARD}
    assert P.INCIDENT_MANAGE not in role_permissions(Role.ADMIN)
    assert P.INCIDENT_MANAGE not in set(GRANT_PERMISSIONS.values())


def test_interaction_content_permissions_belong_to_the_investigator_only() -> None:
    """PRP-104 GD-2: the investigator holds exactly interaction.read/export; nobody else does."""
    assert (P.INTERACTION_READ.value, P.INTERACTION_EXPORT.value) == (
        "interaction.read",
        "interaction.export",
    )
    assert role_permissions(Role.INTERACTION_INVESTIGATOR) == CONTENT
    holders = {r for r, perms in ROLE_PERMISSIONS.items() if perms & CONTENT}
    assert holders == {Role.INTERACTION_INVESTIGATOR}
    assert not CONTENT & role_permissions(Role.ADMIN)
    assert Role.INTERACTION_INVESTIGATOR in PRIVILEGED_ROLES
    # Never a grant permission: a resource-scoped grant can never open captured content.
    assert not CONTENT & set(GRANT_PERMISSIONS.values())


def test_attestation_manage_is_steward_and_admin_only_prp130() -> None:
    assert P.ATTESTATION_MANAGE.value == "attestation.manage"
    holders = {r for r in Role if P.ATTESTATION_MANAGE in role_permissions(r)}
    assert holders == {Role.DOMAIN_STEWARD, Role.ADMIN}
    assert P.ATTESTATION_MANAGE not in set(GRANT_PERMISSIONS.values())
