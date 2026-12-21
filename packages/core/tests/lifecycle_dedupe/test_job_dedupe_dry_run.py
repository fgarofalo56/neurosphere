"""PRP-83 item 2: the job-level dedupe key includes ``dry_run``."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from hitl_cosmos.fake_container import FakeContainer  # pyright: ignore[reportMissingImports]
from lifecycle_cosmos.contract import make_ctx  # pyright: ignore[reportMissingImports]
from neurosphere_core.lifecycle import ActionKind, LifecycleRequest, TargetRef
from neurosphere_core.lifecycle.cosmos import LIFECYCLE_PARTITION_KEY_PATH
from neurosphere_core.lifecycle.jobs import CosmosJobStore, InMemoryJobStore, JobStore, LifecycleJob

CUSTOMER = "contoso"
NOW = datetime(2026, 11, 15, 12, 0, tzinfo=UTC)


def _job(request_id: str, *, dry_run: bool, record: str = "doc-1") -> LifecycleJob:
    return LifecycleJob(
        request=LifecycleRequest(
            request_id=request_id,
            action=ActionKind.DELETE,
            target=TargetRef(target_kind="catalog", container="records", record_id=record),
        ),
        ctx=make_ctx(),
        dry_run=dry_run,
        requested_by="p-7f3a9c21",
        submitted_at=NOW,
    )


@pytest.fixture(params=["memory", "cosmos-fake"])
def store(request: pytest.FixtureRequest) -> JobStore:
    if request.param == "memory":
        return InMemoryJobStore()
    container = FakeContainer((LIFECYCLE_PARTITION_KEY_PATH,))
    return CosmosJobStore(container, customer_id=CUSTOMER)  # type: ignore[arg-type]


def test_the_key_differs_only_by_run_kind() -> None:
    real, dry = _job("a", dry_run=False), _job("b", dry_run=True)
    assert real.dedupe_key != dry.dedupe_key
    assert real.dedupe_key == _job("c", dry_run=False).dedupe_key
    assert real.dedupe_key.startswith(real.request.dedupe_key)


async def test_real_after_pending_dry_run_is_a_separate_job(store: JobStore) -> None:
    dry, created_dry = await store.submit(_job("dry", dry_run=True))
    real, created_real = await store.submit(_job("real", dry_run=False))
    assert (created_dry, created_real) == (True, True)
    assert dry.job_id != real.job_id
    assert real.dry_run is False


async def test_dry_run_after_pending_real_is_a_separate_job(store: JobStore) -> None:
    await store.submit(_job("real", dry_run=False))
    _, created = await store.submit(_job("dry", dry_run=True))
    assert created is True


async def test_identical_real_requests_still_deduplicate(store: JobStore) -> None:
    first, _ = await store.submit(_job("one", dry_run=False))
    second, created = await store.submit(_job("two", dry_run=False))
    assert created is False and second.job_id == first.job_id


async def test_identical_dry_runs_still_deduplicate(store: JobStore) -> None:
    first, _ = await store.submit(_job("one", dry_run=True))
    second, created = await store.submit(_job("two", dry_run=True))
    assert created is False and second.job_id == first.job_id


async def test_a_job_stored_with_todays_key_keeps_working_and_is_not_matched() -> None:
    """A job written before this change has the old key: it is still claimable, and a new
    identical request simply makes a second job (documented rollout behaviour)."""
    container = FakeContainer((LIFECYCLE_PARTITION_KEY_PATH,))
    store = CosmosJobStore(container, customer_id=CUSTOMER)  # type: ignore[arg-type]
    old = _job("old", dry_run=False)
    await store.submit(old)
    assert len(container.docs) == 1
    for row in container.docs.values():
        row["dedupe_key"] = old.request.dedupe_key  # the shape stored before PRP-83
    assert [j.job_id for j in await store.claim(None, 10)] == ["old"]
    _, created = await store.submit(_job("new", dry_run=False))
    assert created is True  # a legacy key is never matched
    assert await store.get("old") is not None
