"""The shared policy checks on the in-memory twin, and on two broken writers they must catch."""

from __future__ import annotations

import asyncio
import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from neurosphere_core.auth.scope.policy import PolicyHead, PrincipalPolicy
from neurosphere_core.auth.scope.policy_admin import (
    InMemoryPolicyAdminRepository,
    next_policy_version,
)
from neurosphere_core.errors import StaleVersionError


def _load_checks() -> ModuleType:
    name = "conformance_policy_checks_memory"
    path = Path(__file__).resolve().with_name("policy_checks.py")
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


checks: Any = _load_checks()

#: The twin is keyed by (customer, principal) and has no document ids, so it answers None where
#: the real stores find another principal's document and refuse it. Both answers deny.
TWIN_DIFFERENCES = {"foreign_principal_is_an_error"}
#: What a failed check raises: a plain assert, or ``pytest.raises`` that saw nothing.
CHECK_FAILED = (AssertionError, pytest.fail.Exception)


async def _run(name: str, admin: InMemoryPolicyAdminRepository) -> None:
    await checks.CHECKS[name](admin, admin.reader)


@pytest.mark.parametrize("name", sorted(set(checks.CHECKS) - TWIN_DIFFERENCES))
async def test_memory_passes(name: str) -> None:
    await _run(name, InMemoryPolicyAdminRepository())


@pytest.mark.parametrize("name", sorted(TWIN_DIFFERENCES))
async def test_memory_difference_still_exists(name: str) -> None:
    with pytest.raises(CHECK_FAILED):
        await _run(name, InMemoryPolicyAdminRepository())


async def _bump(admin: InMemoryPolicyAdminRepository, customer_id: str) -> None:
    head = await admin.reader.get_policy_head(customer_id)
    version = next_policy_version(head.policy_version if head else None)
    admin.reader.put_head(PolicyHead(customer_id=customer_id, policy_version=version))


class _HeadSurvivesRefusal(InMemoryPolicyAdminRepository):
    """Non-atomic: the head is bumped although the principal write is refused."""

    async def put_principal_policy(self, policy: PrincipalPolicy, *, if_match: str | None) -> str:
        try:
            return await super().put_principal_policy(policy, if_match=if_match)
        except StaleVersionError:
            await _bump(self, policy.customer_id)
            raise


class _PrincipalSurvivesContention(InMemoryPolicyAdminRepository):
    """Non-atomic: the principal is written although the head moved in between."""

    async def put_principal_policy(self, policy: PrincipalPolicy, *, if_match: str | None) -> str:
        before = await self.reader.get_policy_head(policy.customer_id)
        await asyncio.sleep(0)
        moved = await self.reader.get_policy_head(policy.customer_id) != before
        etag = await super().put_principal_policy(policy, if_match=if_match)
        if moved:
            raise StaleVersionError("contended", reason="policy_head_contended")
        return etag


@pytest.mark.parametrize(
    ("broken", "name"),
    [
        (_HeadSurvivesRefusal, "stale_replace_writes_nothing"),
        (_HeadSurvivesRefusal, "create_over_existing_writes_nothing"),
        (_HeadSurvivesRefusal, "replace_of_missing_writes_nothing"),
        (_PrincipalSurvivesContention, "no_bump_is_lost"),
    ],
)
async def test_a_non_atomic_write_is_caught(
    broken: type[InMemoryPolicyAdminRepository], name: str
) -> None:
    await _run("create_then_replace", broken())  # broken in one way only
    with pytest.raises(CHECK_FAILED):
        await _run(name, broken())
