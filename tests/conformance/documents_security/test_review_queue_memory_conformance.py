"""The shared ``ReviewQueue`` contract on the in-memory queue, and a queue it must reject.

Plain pytest (no database): proves the contract itself still has teeth, and pins the constants the
PostgreSQL adapter duplicates because it must not import the Cosmos module (PRP-89 item 5).
"""

from __future__ import annotations

import importlib.util
import inspect
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from neurosphere_adapters_postgres.foundation import review_queue as pg_review_queue
from neurosphere_core.catalog import InMemoryReviewQueue, ReviewItem
from neurosphere_core.catalog import review_queue_cosmos as cosmos_review_queue
from neurosphere_core.scope import IdentityScope

_CONTRACT = Path(__file__).resolve().parents[3] / (
    "packages/core/tests/review_queue_cosmos/contract.py"
)


def _load_contract() -> ModuleType:
    name = "conformance_review_queue_contract_memory"
    spec = importlib.util.spec_from_file_location(name, _CONTRACT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


contract = _load_contract()
ReviewQueueContract: Any = contract.ReviewQueueContract


class TestInMemoryReviewQueueContract(ReviewQueueContract):
    @pytest.fixture
    def queue(self) -> InMemoryReviewQueue:
        return InMemoryReviewQueue()


class _LeakyQueue(InMemoryReviewQueue):
    """Broken on purpose: ``get`` ignores the caller's scope."""

    async def get(self, scope: IdentityScope, item_id: str) -> ReviewItem | None:
        return self._items.get(item_id)


class _ForgetfulQueue(InMemoryReviewQueue):
    """Broken on purpose: a replayed id overwrites the first write."""

    async def enqueue(self, scope: IdentityScope, item: ReviewItem) -> bool:
        self._items[item.id] = item
        return True


class _UnboundedQueue(InMemoryReviewQueue):
    """Broken on purpose: ``list_open`` ignores the limit."""

    async def list_open(self, scope: IdentityScope, limit: int = 100) -> tuple[ReviewItem, ...]:
        return await super().list_open(scope, 500)


async def _failures(make: type[InMemoryReviewQueue]) -> list[str]:
    """The contract checks that fail on ``make()``; each check gets an empty queue."""
    failed: list[str] = []
    for name, method in inspect.getmembers(ReviewQueueContract, inspect.isfunction):
        if not name.startswith("test_"):
            continue
        try:
            await method(ReviewQueueContract(), make())
        except (Exception, pytest.fail.Exception):  # a failed pytest.raises is not an Exception
            failed.append(name)
    return failed


@pytest.mark.parametrize("broken", [_LeakyQueue, _ForgetfulQueue, _UnboundedQueue])
async def test_the_contract_rejects_a_broken_queue(broken: type[InMemoryReviewQueue]) -> None:
    assert await _failures(InMemoryReviewQueue) == []
    assert await _failures(broken) != []


def test_constants_duplicated_from_the_cosmos_module_are_equal() -> None:
    assert pg_review_queue.MARKER_KIND == cosmos_review_queue.MARKER_KIND
    assert (
        pg_review_queue.REVIEW_QUEUE_CONTAINER == cosmos_review_queue.DEFAULT_REVIEW_QUEUE_CONTAINER
    )
