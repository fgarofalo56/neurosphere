"""The catalog review queue on a real PostgreSQL (PRP-89 item 5).

Runs the shared ``ReviewQueue`` contract of ``packages/core/tests/review_queue_cosmos`` (loaded by
path, never copied) and the behaviour that only a transactional store has: one winner among
concurrent enqueues, no marker without its item, and strict customer and domain isolation.
Fixtures: ``tests/conformance/conftest.py``.
"""

from __future__ import annotations

import asyncio
import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from neurosphere_adapters_postgres.collection import PgCollection
from neurosphere_adapters_postgres.foundation import review_queue as review_queue_module
from neurosphere_adapters_postgres.foundation.review_queue import (
    REVIEW_QUEUE_CONTAINER,
    REVIEW_QUEUE_FIELDS,
    PostgresReviewQueue,
)
from neurosphere_adapters_postgres.pool import PgDatabase
from neurosphere_core.catalog import ReviewItem

pytestmark = pytest.mark.portable

_CONTRACT = Path(__file__).resolve().parents[3] / (
    "packages/core/tests/review_queue_cosmos/contract.py"
)


def _load_contract() -> ModuleType:
    name = "conformance_review_queue_contract_postgres"
    spec = importlib.util.spec_from_file_location(name, _CONTRACT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


contract = _load_contract()
ReviewQueueContract: Any = contract.ReviewQueueContract
STEWARD: str = contract.STEWARD


def _domain(customer: str, name: str) -> str:
    return f"commercial:{customer}:neurosphere:domain:{name}"


def _override(customer: str, name: str) -> str:
    return f"commercial:{customer}:neurosphere:edge_override:{name}"


def _item(
    item_id: str,
    customer: str,
    domain: str,
    at: str = "2026-10-17T10:00:00Z",
    override: str = "lock-1",
) -> ReviewItem:
    return contract.make_item(
        item_id, domain, at, customer=customer, override_id=_override(customer, override)
    )


async def _clear(db: PgDatabase) -> None:
    async with db.connection() as connection:
        await connection.execute(f'DELETE FROM "{REVIEW_QUEUE_CONTAINER}"')


@pytest.fixture
async def queue(pg_database: PgDatabase) -> PostgresReviewQueue:
    await _clear(pg_database)  # the contract uses fixed ids and one customer
    return PostgresReviewQueue(pg_database)


@pytest.fixture
def rows(pg_database: PgDatabase) -> PgCollection:
    return PgCollection(pg_database, REVIEW_QUEUE_CONTAINER, fields=REVIEW_QUEUE_FIELDS)


class TestPostgresReviewQueueContract(ReviewQueueContract):
    """Every test of the shared contract, on PostgreSQL."""


async def test_concurrent_enqueues_of_one_conflict_have_one_winner(
    queue: PostgresReviewQueue,
) -> None:
    customer = "race-one"
    domain = _domain(customer, "finance")
    scope = contract.make_scope([domain], customer=customer)
    items = [
        _item(f"review:race-{n}", customer, domain, at=f"2026-10-17T10:00:{n:02d}Z")
        for n in range(20)
    ]
    results = await asyncio.gather(*(queue.enqueue(scope, item) for item in items))
    assert results.count(True) == 1
    assert len(await queue.list_open(scope)) == 1


async def test_concurrent_enqueues_of_different_conflicts_all_win(
    queue: PostgresReviewQueue,
) -> None:
    customer = "race-many"
    domain = _domain(customer, "finance")
    scope = contract.make_scope([domain], customer=customer)
    items = [_item(f"review:many-{n}", customer, domain, override=f"lock-{n}") for n in range(10)]
    assert all(await asyncio.gather(*(queue.enqueue(scope, item) for item in items)))
    assert len(await queue.list_open(scope)) == 10


async def test_a_failure_between_marker_and_item_leaves_neither(
    queue: PostgresReviewQueue, rows: PgCollection, monkeypatch: pytest.MonkeyPatch
) -> None:
    customer = "crash-gap"
    domain = _domain(customer, "finance")
    scope = contract.make_scope([domain], customer=customer)
    item = _item("review:gap", customer, domain)
    partition = {"customer_id": customer, "domain_id": domain}

    def fail(_item: ReviewItem) -> dict[str, Any]:
        raise RuntimeError("crash after the marker was written")

    with monkeypatch.context() as patch:
        patch.setattr(review_queue_module, "_body", fail)
        with pytest.raises(RuntimeError):
            await queue.enqueue(scope, item)

    assert await rows.get(partition, review_queue_module._marker_id(item)) is None  # pyright: ignore[reportPrivateUsage]
    assert await rows.get(partition, item.id) is None
    assert await queue.enqueue(scope, item) is True  # not blocked by a leftover marker


async def test_the_same_conflict_can_be_enqueued_again_after_resolve(
    queue: PostgresReviewQueue, rows: PgCollection
) -> None:
    customer = "reopen"
    domain = _domain(customer, "finance")
    scope = contract.make_scope([domain], customer=customer)
    first = _item("review:first", customer, domain)
    again = _item("review:second", customer, domain, at="2026-10-19T10:00:00Z")
    assert await queue.enqueue(scope, first) is True
    assert await queue.enqueue(scope, again) is False  # still open
    await queue.resolve(
        scope,
        first.id,
        resolved_by=STEWARD,
        resolution="kept_curation",
        resolved_at="2026-10-18T09:00:00Z",
    )
    partition = {"customer_id": customer, "domain_id": domain}
    assert await rows.get(partition, review_queue_module._marker_id(first)) is None  # pyright: ignore[reportPrivateUsage]
    assert await queue.enqueue(scope, again) is True
    assert [i.id for i in await queue.list_open(scope)] == ["review:second"]


async def test_markers_are_never_visible(queue: PostgresReviewQueue, rows: PgCollection) -> None:
    customer = "markers"
    domain = _domain(customer, "finance")
    scope = contract.make_scope([domain], customer=customer)
    item = _item("review:visible", customer, domain)
    assert await queue.enqueue(scope, item) is True
    marker_id = review_queue_module._marker_id(item)  # pyright: ignore[reportPrivateUsage]
    partition = {"customer_id": customer, "domain_id": domain}
    assert await rows.get(partition, marker_id) is not None  # it exists in the table
    assert await queue.get(scope, marker_id) is None
    assert [i.id for i in await queue.list_open(scope)] == ["review:visible"]
    with pytest.raises(contract.ForbiddenError):
        await queue.resolve(
            scope,
            marker_id,
            resolved_by=STEWARD,
            resolution="kept_curation",
            resolved_at="2026-10-18T09:00:00Z",
        )


async def test_customers_and_domains_are_isolated_with_the_same_item_id(
    queue: PostgresReviewQueue,
) -> None:
    cust_a, cust_b = "iso-a", "iso-b"
    a1, a2 = _domain(cust_a, "d1"), _domain(cust_a, "d2")
    b1, b2 = _domain(cust_b, "d1"), _domain(cust_b, "d2")
    scope_a1 = contract.make_scope([a1], customer=cust_a)
    scope_a2 = contract.make_scope([a2], customer=cust_a)
    scope_b = contract.make_scope([b1, b2], customer=cust_b)
    for scope, customer, domain in (
        (scope_a1, cust_a, a1),
        (scope_a2, cust_a, a2),
        (scope_b, cust_b, b1),
        (scope_b, cust_b, b2),
    ):
        assert await queue.enqueue(scope, _item("review:same", customer, domain)) is True

    found = await queue.get(scope_a1, "review:same")
    assert found is not None
    assert (found.customer_id, found.domain_id) == (cust_a, a1)
    assert [(i.customer_id, i.domain_id) for i in await queue.list_open(scope_a1)] == [(cust_a, a1)]
    assert [(i.customer_id, i.domain_id) for i in await queue.list_open(scope_a2)] == [(cust_a, a2)]
    assert {(i.customer_id, i.domain_id) for i in await queue.list_open(scope_b)} == {
        (cust_b, b1),
        (cust_b, b2),
    }

    # a scope with the other customer's domain names sees nothing of it
    foreign = contract.make_scope([b1], customer=cust_a)
    assert await queue.get(foreign, "review:same") is None
    assert await queue.list_open(foreign) == ()

    # resolving in A / D1 leaves every other copy open
    await queue.resolve(
        scope_a1,
        "review:same",
        resolved_by=STEWARD,
        resolution="accepted_inference",
        resolved_at="2026-10-18T09:00:00Z",
    )
    assert await queue.list_open(scope_a1) == ()
    assert len(await queue.list_open(scope_a2)) == 1
    assert len(await queue.list_open(scope_b)) == 2


async def test_list_open_is_ordered_and_bounded_across_domains(
    queue: PostgresReviewQueue,
) -> None:
    customer = "merge"
    domains = [_domain(customer, name) for name in ("d1", "d2", "d3")]
    scope = contract.make_scope(domains, customer=customer)
    for n in range(9):  # created_at rises while the domain rotates
        item = _item(
            f"review:m{n}",
            customer,
            domains[n % 3],
            at=f"2026-10-17T10:{n:02d}:00Z",
            override=f"lock-{n}",
        )
        assert await queue.enqueue(scope, item) is True
    ids = [f"review:m{n}" for n in range(9)]
    assert [i.id for i in await queue.list_open(scope)] == ids
    assert [i.id for i in await queue.list_open(scope, limit=4)] == ids[:4]
    assert [i.id for i in await queue.list_open(scope, limit=10_000)] == ids  # clamped to 500
