"""The shared ``ReviewQueue`` contract on the in-memory queue, and a queue it must reject.

Plain pytest (no database): proves the contract itself still has teeth, and pins the constants the
PostgreSQL adapter duplicates because it must not import the Cosmos module (PRP-89 item 5).
Also here: what the PostgreSQL queue answers when nothing listens on its port.
"""

from __future__ import annotations

import importlib.util
import inspect
import socket
import sys
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from neurosphere_adapters_postgres.foundation import review_queue as pg_review_queue
from neurosphere_adapters_postgres.foundation.review_queue import PostgresReviewQueue
from neurosphere_adapters_postgres.pool import PgDatabase
from neurosphere_adapters_postgres.settings import PostgresSettings
from neurosphere_core.catalog import InMemoryReviewQueue, ReviewItem
from neurosphere_core.catalog import review_queue_cosmos as cosmos_review_queue
from neurosphere_core.errors import DependencyTransientError, ForbiddenError
from neurosphere_core.scope import IdentityScope
from pydantic import SecretStr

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


async def _resolve(
    queue: InMemoryReviewQueue | PostgresReviewQueue, scope: IdentityScope, item_id: str
) -> ReviewItem:
    return await queue.resolve(
        scope,
        item_id,
        resolved_by=contract.STEWARD,
        resolution="kept_curation",
        resolved_at="2026-10-18T09:00:00Z",
    )


async def test_a_late_resolve_keeps_the_newer_item_the_only_open_one() -> None:
    """The same sequence as on PostgreSQL in ``test_review_queue_postgres``."""
    queue = InMemoryReviewQueue()
    scope = contract.make_scope([contract.FINANCE])
    one, two, three = (contract.make_item(f"review:late-{n}") for n in (1, 2, 3))
    assert await queue.enqueue(scope, one) is True
    await _resolve(queue, scope, one.id)
    assert await queue.enqueue(scope, two) is True
    await _resolve(queue, scope, one.id)
    assert await queue.enqueue(scope, three) is False
    assert [i.id for i in await queue.list_open(scope)] == [two.id]


def _closed_port() -> int:
    """A port of 127.0.0.1 that was free a moment ago."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


@pytest.fixture
async def unreachable() -> AsyncIterator[PostgresReviewQueue]:
    db = PgDatabase(
        PostgresSettings(
            environment="local",
            host="127.0.0.1",
            port=_closed_port(),
            database="postgres",
            user="postgres",
            auth="password",
            password=SecretStr("postgres"),
        )
    )
    try:
        yield PostgresReviewQueue(db)
    finally:
        await db.close()


@pytest.mark.parametrize("operation", ["enqueue", "get", "list_open", "resolve"])
async def test_an_unreachable_database_has_the_reason_code_of_the_cosmos_queue(
    unreachable: PostgresReviewQueue, operation: str
) -> None:
    scope = contract.make_scope([contract.FINANCE])
    item = contract.make_item()
    calls: dict[str, Callable[[], Awaitable[object]]] = {
        "enqueue": lambda: unreachable.enqueue(scope, item),
        "get": lambda: unreachable.get(scope, item.id),
        "list_open": lambda: unreachable.list_open(scope),
        "resolve": lambda: _resolve(unreachable, scope, item.id),
    }
    with pytest.raises(DependencyTransientError) as caught:
        await calls[operation]()
    assert caught.value.reason == "review_queue_unavailable"
    assert caught.value.retryable is True


async def test_a_scope_refusal_stays_forbidden_when_the_database_is_unreachable(
    unreachable: PostgresReviewQueue,
) -> None:
    with pytest.raises(ForbiddenError):
        await unreachable.enqueue(contract.make_scope([contract.RETAIL]), contract.make_item())
    with pytest.raises(ForbiddenError):
        await _resolve(unreachable, contract.make_scope([]), "review:one")
