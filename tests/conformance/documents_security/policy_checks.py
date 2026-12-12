"""Shared checks for every policy store: the read side and the write side over the same documents.

Each check takes ``(admin, reader)`` and uses customers of its own, so a shared table is fine.
Load this module by file path under a unique name. ``CHECKS`` is the suite.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime

import pytest
from neurosphere_core.auth.scope.permissions import Role
from neurosphere_core.auth.scope.policy import (
    PolicyGrant,
    PolicyRepository,
    PolicyRoleAssignment,
    PrincipalPolicy,
)
from neurosphere_core.auth.scope.policy_admin import PolicyAdminRepository, empty_principal_policy
from neurosphere_core.errors import DependencyTransientError, InvalidSchemaError, StaleVersionError

Check = Callable[[PolicyAdminRepository, PolicyRepository], Awaitable[None]]

_WRITERS = 8


def new_customer() -> str:
    return f"cust-{uuid.uuid4().hex[:12]}"


def principal_of(customer: str, pseudonym: str | None = None) -> str:
    return f"commercial:{customer}:entra:person:p-{pseudonym or uuid.uuid4().hex * 2}"


def new_policy(customer: str, *domains: str, principal: str | None = None) -> PrincipalPolicy:
    policy = empty_principal_policy(customer, principal or principal_of(customer))
    memberships = tuple(f"commercial:{customer}:catalog:domain:{name}" for name in domains)
    return policy.model_copy(update={"domain_memberships": memberships})


async def version(reader: PolicyRepository, customer: str) -> str | None:
    head = await reader.get_policy_head(customer)
    return None if head is None else head.policy_version


async def put_until_written(admin: PolicyAdminRepository, policy: PrincipalPolicy) -> int:
    """Create ``policy`` as a caller that retries a contended head; returns the refusals seen.

    A contended write must have left nothing behind, or the retry could never create it.
    """
    for refusals in range(500):
        try:
            await admin.put_principal_policy(policy, if_match=None)
        except StaleVersionError as exc:
            assert exc.reason == "policy_head_contended"
            assert await admin.get_with_etag(policy.customer_id, policy.principal_id) is None
            await asyncio.sleep(0.002)
        else:
            return refusals
    raise AssertionError("the head stayed contended")


# --------------------------------------------------------------------------- one writer


async def check_missing_is_none(admin: PolicyAdminRepository, reader: PolicyRepository) -> None:
    customer = new_customer()
    principal = principal_of(customer)
    assert await reader.get_policy_head(customer) is None
    assert await reader.get_principal_policy(customer, principal) is None
    assert await admin.get_with_etag(customer, principal) is None
    assert await admin.list_principals(customer) == []


async def check_create_then_replace(admin: PolicyAdminRepository, reader: PolicyRepository) -> None:
    customer = new_customer()
    first = new_policy(customer, "finance")
    etag = await admin.put_principal_policy(first, if_match=None)
    assert etag
    assert await version(reader, customer) == "admin-1"
    assert await reader.get_principal_policy(customer, first.principal_id) == first
    assert await admin.get_with_etag(customer, first.principal_id) == (first, etag)

    second = new_policy(customer, "finance", "hr", principal=first.principal_id)
    new_etag = await admin.put_principal_policy(second, if_match=etag)
    assert new_etag not in ("", etag)
    assert await version(reader, customer) == "admin-2"
    assert await reader.get_principal_policy(customer, first.principal_id) == second
    assert await admin.get_with_etag(customer, first.principal_id) == (second, new_etag)


async def check_full_document_round_trip(
    admin: PolicyAdminRepository, reader: PolicyRepository
) -> None:
    customer = new_customer()
    expires = datetime(2099, 1, 2, 3, 4, 5, 678901, tzinfo=UTC)
    policy = PrincipalPolicy.model_validate(
        {
            **new_policy(customer, "finance").model_dump(),
            "role_assignments": (
                PolicyRoleAssignment(
                    assignment_id="ra-1",
                    role=Role.ADMIN,
                    domain_ids=(f"commercial:{customer}:catalog:domain:finance",),
                    expires_at=expires,
                    reason="Zoë “quoted” 日本語 'x'; --",
                ),
            ),
            "grants": (
                PolicyGrant.model_validate(
                    {
                        "grant_id": "g-1",
                        "resource_id": f"commercial:{customer}:foundry:agent:bot",
                        "permissions": ["read", "export"],
                        "expires_at": expires,
                        "reason": "incident review",
                    }
                ),
            ),
        }
    )
    await admin.put_principal_policy(policy, if_match=None)
    assert await reader.get_principal_policy(customer, policy.principal_id) == policy


async def _refused(admin: PolicyAdminRepository, policy: PrincipalPolicy, etag: str | None) -> None:
    with pytest.raises(StaleVersionError) as caught:
        await admin.put_principal_policy(policy, if_match=etag)
    assert caught.value.reason == "policy_modified"


async def check_stale_replace_writes_nothing(
    admin: PolicyAdminRepository, reader: PolicyRepository
) -> None:
    customer = new_customer()
    first = new_policy(customer, "finance")
    old = await admin.put_principal_policy(first, if_match=None)
    second = new_policy(customer, "hr", principal=first.principal_id)
    current = await admin.put_principal_policy(second, if_match=old)
    await _refused(admin, first, old)
    await _refused(admin, first, "never-an-etag")
    assert await version(reader, customer) == "admin-2"
    assert await admin.get_with_etag(customer, first.principal_id) == (second, current)


async def check_create_over_existing_writes_nothing(
    admin: PolicyAdminRepository, reader: PolicyRepository
) -> None:
    customer = new_customer()
    first = new_policy(customer, "finance")
    etag = await admin.put_principal_policy(first, if_match=None)
    await _refused(admin, new_policy(customer, "hr", principal=first.principal_id), None)
    assert await version(reader, customer) == "admin-1"
    assert await admin.get_with_etag(customer, first.principal_id) == (first, etag)


async def check_replace_of_missing_writes_nothing(
    admin: PolicyAdminRepository, reader: PolicyRepository
) -> None:
    customer = new_customer()
    missing = new_policy(customer, "finance")
    await _refused(admin, missing, "never-an-etag")
    assert await reader.get_policy_head(customer) is None
    assert await reader.get_principal_policy(customer, missing.principal_id) is None

    await admin.put_principal_policy(new_policy(customer), if_match=None)
    await _refused(admin, missing, "never-an-etag")
    assert await version(reader, customer) == "admin-1"
    assert await reader.get_principal_policy(customer, missing.principal_id) is None


async def check_list_principals(admin: PolicyAdminRepository, reader: PolicyRepository) -> None:
    customer, other = new_customer(), new_customer()
    policies = [new_policy(customer, "finance") for _ in range(4)]
    for policy in (*policies, new_policy(other)):
        await admin.put_principal_policy(policy, if_match=None)
    expected = sorted(policies, key=lambda p: p.id)
    assert await admin.list_principals(customer) == expected  # sorted, and no head in it
    assert await admin.list_principals(customer, limit=3) == expected[:3]
    for limit in (0, 1001):
        with pytest.raises(InvalidSchemaError) as caught:
            await admin.list_principals(customer, limit=limit)
        assert caught.value.reason == "limit_out_of_range"


# --------------------------------------------------------------------------- isolation


async def check_customers_are_isolated(
    admin: PolicyAdminRepository, reader: PolicyRepository
) -> None:
    """Both customers hold a principal with the SAME document id."""
    a, b = new_customer(), new_customer()
    pseudonym = uuid.uuid4().hex * 2
    policy_a = new_policy(a, "finance", principal=principal_of(a, pseudonym))
    policy_b = new_policy(b, "hr", principal=principal_of(b, pseudonym))
    assert policy_a.id == policy_b.id
    etag_a = await admin.put_principal_policy(policy_a, if_match=None)

    assert await reader.get_policy_head(b) is None
    assert await reader.get_principal_policy(b, policy_b.principal_id) is None
    assert await admin.get_with_etag(b, policy_b.principal_id) is None
    assert await admin.list_principals(b) == []
    await _refused(admin, policy_b, etag_a)  # A's etag opens nothing of B

    await admin.put_principal_policy(policy_b, if_match=None)
    assert await version(reader, b) == "admin-1"
    assert await version(reader, a) == "admin-1"
    assert await reader.get_principal_policy(a, policy_a.principal_id) == policy_a
    assert await reader.get_principal_policy(b, policy_b.principal_id) == policy_b
    assert await admin.list_principals(b) == [policy_b]


async def check_foreign_principal_is_an_error(
    admin: PolicyAdminRepository, reader: PolicyRepository
) -> None:
    """Asking customer A for B's principal finds A's document with that id: refuse it."""
    a, b = new_customer(), new_customer()
    pseudonym = uuid.uuid4().hex * 2
    await admin.put_principal_policy(
        new_policy(a, principal=principal_of(a, pseudonym)), if_match=None
    )
    for read in (reader.get_principal_policy, admin.get_with_etag):
        with pytest.raises(DependencyTransientError) as caught:
            await read(a, principal_of(b, pseudonym))
        assert caught.value.reason == "policy_document_invalid"
        assert caught.value.status == 502


# --------------------------------------------------------------------------- concurrency


async def check_two_first_writers(admin: PolicyAdminRepository, reader: PolicyRepository) -> None:
    """No head yet: one creates it, the other notices and bumps it. Neither write is lost."""
    customer = new_customer()
    policies = [new_policy(customer, "finance"), new_policy(customer, "hr")]
    await asyncio.gather(*(admin.put_principal_policy(p, if_match=None) for p in policies))
    assert await version(reader, customer) == "admin-2"
    assert len(await admin.list_principals(customer)) == 2


async def check_no_bump_is_lost(admin: PolicyAdminRepository, reader: PolicyRepository) -> None:
    customer = new_customer()
    policies = [new_policy(customer, "finance") for _ in range(_WRITERS)]
    await asyncio.gather(*(put_until_written(admin, p) for p in policies))
    assert await version(reader, customer) == f"admin-{_WRITERS}"
    expected = sorted(policies, key=lambda p: p.id)
    assert await admin.list_principals(customer) == expected


async def check_one_winner_per_principal(
    admin: PolicyAdminRepository, reader: PolicyRepository
) -> None:
    customer = new_customer()
    principal = principal_of(customer)
    etag: str | None = None
    for expected in ("admin-1", "admin-2"):  # racing creates, then racing replaces
        rivals = [new_policy(customer, f"d{n}", principal=principal) for n in range(_WRITERS)]
        results = await asyncio.gather(
            *(admin.put_principal_policy(p, if_match=etag) for p in rivals), return_exceptions=True
        )
        winners = [n for n, result in enumerate(results) if isinstance(result, str)]
        assert len(winners) == 1
        for result in results:
            if not isinstance(result, str):
                assert isinstance(result, StaleVersionError)
                assert result.reason == "policy_modified"
        etag = str(results[winners[0]])
        assert await version(reader, customer) == expected
        assert await admin.get_with_etag(customer, principal) == (rivals[winners[0]], etag)


CHECKS: dict[str, Check] = {
    "missing_is_none": check_missing_is_none,
    "create_then_replace": check_create_then_replace,
    "full_document_round_trip": check_full_document_round_trip,
    "stale_replace_writes_nothing": check_stale_replace_writes_nothing,
    "create_over_existing_writes_nothing": check_create_over_existing_writes_nothing,
    "replace_of_missing_writes_nothing": check_replace_of_missing_writes_nothing,
    "list_principals": check_list_principals,
    "customers_are_isolated": check_customers_are_isolated,
    "foreign_principal_is_an_error": check_foreign_principal_is_an_error,
    "two_first_writers": check_two_first_writers,
    "no_bump_is_lost": check_no_bump_is_lost,
    "one_winner_per_principal": check_one_winner_per_principal,
}
