"""Issue 540: the deployment-owner list of the claim role mapping.

A listed Entra user object id holds exactly five roles (viewer, analyst, domain_steward, admin,
security_auditor) over every active registered domain plus the customer control domain, time
bound to the token, never ``interaction_investigator``, never on an app-only token.
Helpers are local on purpose (same-named test packages shadow each other in one session).
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from neurosphere_core.auth.jwt import VerifiedClaims
from neurosphere_core.auth.scope import (
    OWNER_ROLES,
    ClaimRoleMapping,
    ClaimRoleMappingError,
    InMemoryPolicyRepository,
    NoRevocationCheck,
    PrincipalPseudonymizer,
    PseudonymKey,
    Role,
    ScopeDerivationConfig,
    ScopeDeriver,
    customer_control_domain_id,
    parse_claim_role_mapping,
)
from neurosphere_core.cloud import CloudName
from neurosphere_core.errors import DependencyTransientError

TENANT = "0f1e2d3c-4b5a-4968-8776-a5b4c3d2e1f0"
AUDIENCE = "api://neurosphere-test-api"
OWNER = "6c1d2e3f-4a5b-4c6d-8e7f-90a1b2c3d4e5"
OTHER = "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d"
CUSTOMER = "contoso"
T0 = 1_800_000_000.0
TTL = 30.0
FINANCE = "commercial:contoso:catalog:domain:finance"
SALES = "commercial:contoso:catalog:domain:sales"
FOREIGN = "commercial:fabrikam:catalog:domain:finance"
CONTROL = customer_control_domain_id("commercial", CUSTOMER)
FIVE = {"viewer", "analyst", "domain_steward", "admin", "security_auditor"}


def at(offset: float) -> datetime:
    return datetime.fromtimestamp(T0, UTC) + timedelta(seconds=offset)


class Clock:
    def __init__(self) -> None:
        self.now = T0

    def __call__(self) -> float:
        return self.now


class Directory:
    def __init__(self, *domains: str) -> None:
        self.domains = list(domains)
        self.calls = 0

    async def active_domain_ids(self, customer_id: str) -> tuple[str, ...]:
        self.calls += 1
        return tuple(self.domains)


def claims(object_id: str = OWNER, **extra: Any) -> VerifiedClaims:
    fields: dict[str, Any] = {
        "issuer_kind": "entra",
        "cloud": CloudName.COMMERCIAL,
        "issuer": f"https://login.microsoftonline.com/{TENANT}/v2.0",
        "audience": AUDIENCE,
        "tenant_id": TENANT,
        "object_id": object_id,
        "subject": "subject-" + object_id[:8],
        "token_version": "2.0",
        "issued_at": at(-60),
        "not_before": at(-60),
        "expires_at": at(3600),
        "identity_type": "user",
        "scopes": ("access_as_user",),
    }
    fields.update(extra)
    return VerifiedClaims(**fields)


def owners_only(*object_ids: str) -> ClaimRoleMapping:
    raw = {
        "tenant_id": TENANT,
        "audience": AUDIENCE,
        "owners": [{"object_id": o} for o in object_ids],
    }
    parsed = parse_claim_role_mapping(json.dumps(raw))
    assert parsed is not None
    return parsed


def deriver(mapping: ClaimRoleMapping, directory: Directory | None, clock: Clock) -> ScopeDeriver:
    cfg = ScopeDerivationConfig(
        cloud=CloudName.COMMERCIAL,
        tenant_id=TENANT,
        customer_id=CUSTOMER,
        policy_cache_ttl_seconds=TTL,
    )
    pseudonymizer = PrincipalPseudonymizer(
        PseudonymKey(
            bytes(range(32)),
            reference="https://ns-test-kv.vault.azure.net/secrets/principal-pseudonym-key",
        )
    )
    return ScopeDeriver(
        cfg,
        policy_repository=InMemoryPolicyRepository(),
        pseudonymizer=pseudonymizer,
        revocation_checker=NoRevocationCheck(),
        clock=clock,
        claim_mapping=mapping,
        domain_directory=directory,
    )


def role_map(derivation: Any) -> dict[str, tuple[str, ...]]:
    scope = derivation.scope.to_contract()
    return {r.role: tuple(d.root for d in r.domain_ids) for r in scope.roles}


# --------------------------------------------------------------------------- parsing


def test_owners_only_document_is_accepted() -> None:
    mapping = owners_only(OWNER.upper())
    assert mapping.entries == ()
    assert [o.object_id for o in mapping.owners] == [OWNER]


def test_owner_roles_are_the_five_and_never_the_investigator() -> None:
    assert {r.value for r in OWNER_ROLES} == FIVE
    assert Role.INTERACTION_INVESTIGATOR not in OWNER_ROLES


def test_document_with_entries_and_owners_parses() -> None:
    raw = {
        "tenant_id": TENANT,
        "audience": AUDIENCE,
        "entries": [
            {
                "id": "ns-admins",
                "claim": "roles",
                "value": "admin",
                "role": "admin",
                "domains": "all",
                "customer_control": True,
            }
        ],
        "owners": [{"object_id": OWNER}],
    }
    parsed = parse_claim_role_mapping(json.dumps(raw))
    assert parsed is not None
    assert len(parsed.entries) == 1 and len(parsed.owners) == 1


def _refuse(doc: dict[str, Any], reason: str) -> None:
    with pytest.raises(ClaimRoleMappingError) as caught:
        parse_claim_role_mapping(json.dumps(doc))
    assert caught.value.reason == reason
    assert OWNER not in str(caught.value)


def _doc(**over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "tenant_id": TENANT,
        "audience": AUDIENCE,
        "owners": [{"object_id": OWNER}],
    }
    base.update(over)
    return base


@pytest.mark.parametrize(
    ("owners", "reason"),
    [
        ([], "invalid_owners"),
        ("nope", "invalid_owners"),
        ([{"object_id": OWNER}] * 2, "duplicate_owner"),
        (
            [{"object_id": f"{i:08d}-0000-4000-8000-000000000000"} for i in range(9)],
            "too_many_owners",
        ),
        (["x"], "invalid_owner_entry"),
        ([{}], "invalid_owner_entry"),
        ([{"object_id": OWNER, "role": "admin"}], "invalid_owner_entry"),
        ([{"object_id": "not-a-guid"}], "invalid_owner_object_id"),
        ([{"object_id": 7}], "invalid_owner_object_id"),
    ],
)
def test_invalid_owner_lists_use_closed_reasons(owners: Any, reason: str) -> None:
    _refuse(_doc(owners=owners), reason)


def test_missing_entries_without_owners_keeps_its_old_reason() -> None:
    _refuse({"tenant_id": TENANT, "audience": AUDIENCE}, "missing_key")
    _refuse({"tenant_id": TENANT, "audience": AUDIENCE, "entries": []}, "invalid_entries")


def test_unknown_top_level_key_is_still_refused() -> None:
    _refuse(_doc(extra=1), "unknown_key")


# --------------------------------------------------------------------------- derivation


async def test_owner_gets_exactly_the_five_roles_over_registry_and_control() -> None:
    clock = Clock()
    d = deriver(owners_only(OWNER), Directory(FINANCE, SALES), clock)
    derivation = await d.derive(claims())
    expected = tuple(sorted((CONTROL, FINANCE, SALES)))
    assert role_map(derivation) == {role: expected for role in FIVE}
    assert {g.claim for g in derivation.claim_grants} == {"owner"}
    assert all(g.expires_at == at(3600) for g in derivation.claim_grants)
    scope = derivation.scope.to_contract()
    assert all(r.expires_at is not None for r in scope.roles)


async def test_new_domain_appears_after_the_cache_ttl() -> None:
    clock = Clock()
    directory = Directory(FINANCE)
    d = deriver(owners_only(OWNER), directory, clock)
    first = await d.derive(claims())
    directory.domains.append(SALES)
    clock.now += TTL / 2
    assert SALES not in role_map(await d.derive(claims()))["admin"]
    clock.now += TTL
    later = await d.derive(claims())
    assert SALES in role_map(later)["admin"]
    assert SALES not in role_map(first)["admin"]


async def test_non_listed_object_id_gets_nothing() -> None:
    d = deriver(owners_only(OWNER), Directory(FINANCE), Clock())
    derivation = await d.derive(claims(OTHER))
    assert role_map(derivation) == {}
    assert derivation.claim_grants == ()


async def test_app_only_token_gets_nothing() -> None:
    d = deriver(owners_only(OWNER), Directory(FINANCE), Clock())
    variants: list[dict[str, Any]] = [{"identity_type": "app"}, {"scopes": ()}]
    for extra in variants:
        derivation = await d.derive(claims(**extra))
        assert role_map(derivation) == {}


async def test_wrong_audience_gets_nothing() -> None:
    d = deriver(owners_only(OWNER), Directory(FINANCE), Clock())
    assert role_map(await d.derive(claims(audience="api://other"))) == {}


async def test_foreign_customer_domain_is_dropped() -> None:
    d = deriver(owners_only(OWNER), Directory(FINANCE, FOREIGN), Clock())
    assert FOREIGN not in role_map(await d.derive(claims()))["admin"]


async def test_owner_without_directory_fails_closed() -> None:
    d = deriver(owners_only(OWNER), None, Clock())
    with pytest.raises(DependencyTransientError) as caught:
        await d.derive(claims())
    assert caught.value.reason == "domain_directory_unavailable"


async def test_owner_domain_overflow_is_refused_not_truncated() -> None:
    domains = [f"commercial:contoso:catalog:domain:d{i:04d}" for i in range(1000)]
    d = deriver(owners_only(OWNER), Directory(*domains), Clock())
    with pytest.raises(DependencyTransientError) as caught:
        await d.derive(claims())
    assert caught.value.reason == "role_mapping_domain_overflow"
