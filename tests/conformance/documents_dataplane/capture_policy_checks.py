"""Checks every ``CapturePolicyStore`` must pass. ``world`` is the store."""

from __future__ import annotations

import asyncio
import uuid
from typing import Any

import pytest
from dp_support import CORE_TESTS, load
from neurosphere_core.errors import InvalidSchemaError, StaleVersionError
from neurosphere_core.interactions.policy import parse_capture_policy

helpers: Any = load(
    "dp_policy_helpers", CORE_TESTS / "interaction_capture_policy" / "policy_helpers.py"
)


def _customer() -> str:
    return f"c{uuid.uuid4().hex[:12]}"


def policy(customer: str, policy_id: str = "support-capture", **overrides: Any) -> Any:
    return parse_capture_policy(
        helpers.policy_doc(
            customer_id=customer,
            capture_policy_id=policy_id,
            domain_id=f"commercial:{customer}:neurosphere:domain:support",
            **overrides,
        )
    )


async def check_create_is_create_only(store: Any) -> None:
    customer = _customer()
    made = await store.create(policy(customer))
    with pytest.raises(StaleVersionError) as taken:
        await store.create(policy(customer, display_name="other"))
    assert taken.value.reason == "capture_policy_exists"
    found = await store.get("support-capture", customer_id=customer)
    assert (found.policy, found.etag) == (policy(customer), made.etag)


async def check_concurrent_creates_have_one_winner(store: Any) -> None:
    customer = _customer()
    results = await asyncio.gather(
        *(store.create(policy(customer)) for _ in range(6)), return_exceptions=True
    )
    assert sum(not isinstance(r, BaseException) for r in results) == 1


async def check_replace_needs_the_current_etag(store: Any) -> None:
    customer = _customer()
    first = await store.create(policy(customer))
    second = await store.replace(
        policy(customer, version=2, previous_version=1), if_match=first.etag
    )
    assert second.etag != first.etag
    for stale in (first.etag, "nope"):
        with pytest.raises(StaleVersionError) as lost:
            await store.replace(policy(customer), if_match=stale)
        assert lost.value.reason == "capture_policy_modified"
    with pytest.raises(StaleVersionError):
        await store.replace(policy(customer, "missing"), if_match=second.etag)
    assert (await store.get("support-capture", customer_id=customer)).policy.version == 2


async def check_lists_are_per_customer_and_ordered(store: Any) -> None:
    one, two = _customer(), _customer()
    for policy_id in ("b", "c", "a"):
        await store.create(policy(one, policy_id))
    await store.create(policy(two, "a"))
    found = await store.list(customer_id=one)
    assert [s.policy.policy_id for s in found] == ["a", "b", "c"]
    assert [s.policy.policy_id for s in await store.list(customer_id=one, limit=2)] == ["a", "b"]
    assert await store.list(customer_id=_customer()) == []
    assert await store.get("b", customer_id=two) is None
    with pytest.raises(InvalidSchemaError):
        await store.list(limit=0)


async def check_an_id_of_two_customers_needs_the_customer(store: Any) -> None:
    one, two = _customer(), _customer()
    shared = f"p-{uuid.uuid4().hex[:8]}"
    await store.create(policy(one, shared))
    assert (await store.get(shared)).policy.customer == one
    await store.create(policy(two, shared))
    with pytest.raises(InvalidSchemaError):
        await store.get(shared)


CHECKS = {
    name.removeprefix("check_"): check
    for name, check in list(globals().items())
    if name.startswith("check_")
}
