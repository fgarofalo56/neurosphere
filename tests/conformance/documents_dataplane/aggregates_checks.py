"""Checks every ``AggregateStore`` must pass. ``world`` is the store; reads are compared with the
in-memory oracle where the result has shape (selection, ordering, subject ranking)."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from neurosphere_core.aggregates.models import (
    AggregateStatus,
    AggregateWindow,
    Contribution,
    EventFact,
    SubjectPoint,
    aggregate_doc_id,
    format_bucket,
)
from neurosphere_core.aggregates.store import InMemoryAggregateStore
from neurosphere_core.errors import InvalidSchemaError

NOW = datetime(2026, 11, 14, 12, 0, tzinfo=UTC)
DOMAIN = "dom-a"
DAY = date(2026, 11, 14)


def _customer() -> str:
    return f"c{uuid.uuid4().hex[:12]}"


def window(hours: int = 4) -> AggregateWindow:
    end = NOW + timedelta(hours=1)
    return AggregateWindow(start=end - timedelta(hours=hours), end=end)


def point(
    customer: str, key: str, offset: int = 0, *, domain: str = DOMAIN, events: int = 3
) -> SubjectPoint:
    start = format_bucket(NOW - timedelta(hours=offset))
    return SubjectPoint(
        id=aggregate_doc_id(customer, domain, "subject", "hour", start, key),
        customer_id=customer,
        domain_id=domain,
        grain="hour",
        bucket_start=start,
        series_key=key,
        watermark=start,
        complete=True,
        subject_kind=key.split(":", 1)[0],  # type: ignore[arg-type]
        subject_key=key,
        event_count=events,
        missing_duration_count=0,
        unknown_outcome_count=0,
    )


def contribution(
    customer: str, cid: str, at: str = "2026-11-14T10:00:00.000000Z", domain: str = DOMAIN
) -> Contribution:
    return Contribution(
        id=cid,
        customer_id=customer,
        domain_id=domain,
        origin="event",
        occurred_at=at,
        observed_at=at,
        event=EventFact(duration_ms=10, outcome="success"),
    )


async def _put(store: Any, customer: str, docs: list[SubjectPoint]) -> None:
    buckets: dict[tuple[str, str], list[SubjectPoint]] = {}
    for doc in docs:
        buckets.setdefault((doc.domain_id, doc.bucket_start), []).append(doc)
    for (domain, start), bucket in buckets.items():
        await store.replace_bucket(customer, domain, "hour", start, bucket)


def _fixture(customer: str) -> list[SubjectPoint]:
    return [point(customer, f"agent:a{n}", offset) for n in range(4) for offset in (0, 1, 2)] + [
        point(customer, "tool:t1"),
        point(customer, "model:x/y", 3),
    ]


async def check_contributions_round_trip_and_delete_is_idempotent(store: Any) -> None:
    customer = _customer()
    await store.put_contribution(contribution(customer, "c-1"))
    changed = contribution(customer, "c-1", "2026-11-14T11:00:00.000000Z")
    await store.put_contribution(changed)
    assert await store.get_contribution(customer, "c-1") == changed
    await store.delete_contribution(customer, "c-1")
    await store.delete_contribution(customer, "c-1")
    assert await store.get_contribution(customer, "c-1") is None


async def check_contributions_of_one_day_and_domain_sorted(store: Any) -> None:
    customer = _customer()
    rows = {
        "c-b": "2026-11-14T00:00:00.000000Z",
        "c-a": "2026-11-14T23:59:59.999999Z",
        "c-before": "2026-11-13T23:59:59.999999Z",
        "c-after": "2026-11-15T00:00:00.000000Z",
    }
    for cid, at in rows.items():
        await store.put_contribution(contribution(customer, cid, at))
    await store.put_contribution(contribution(customer, "c-other", domain="dom-b"))
    found = await store.list_contributions(customer, DOMAIN, DAY)
    assert [c.id for c in found] == ["c-a", "c-b"]


async def check_replace_bucket_leaves_exactly_the_docs(store: Any) -> None:
    customer = _customer()
    start = format_bucket(NOW)
    first = [point(customer, "agent:a"), point(customer, "agent:b")]
    await store.replace_bucket(customer, DOMAIN, "hour", start, first)
    elsewhere = point(customer, "agent:z", domain="dom-b")
    await store.replace_bucket(customer, "dom-b", "hour", start, [elsewhere])
    second = [point(customer, "agent:b", events=9), point(customer, "agent:c")]
    for _ in range(2):
        await store.replace_bucket(customer, DOMAIN, "hour", start, second)
        found = await store.latest_subject_points(
            customer, DOMAIN, "agent", ["agent:a", "agent:b", "agent:c"], window()
        )
        assert sorted(found.points) == ["agent:b", "agent:c"]
        assert found.points["agent:b"].event_count == 9
    other = await store.latest_subject_points(customer, "dom-b", "agent", ["agent:z"], window())
    assert list(other.points) == ["agent:z"]


async def check_reads_equal_the_in_memory_store(store: Any) -> None:
    customer = _customer()
    oracle = InMemoryAggregateStore()
    docs = _fixture(customer)
    await _put(store, customer, docs)
    await _put(oracle, customer, docs)
    for max_series, max_points in ((50, 100), (2, 2), (1, 1)):
        bounds = {"max_series": max_series, "max_points": max_points}
        args = (customer, DOMAIN, "subject", "hour", window())
        assert await store.query(*args, **bounds) == await oracle.query(*args, **bounds)
    keys = [f"agent:a{n}" for n in range(4)] + ["agent:none"]
    assert await store.latest_subject_points(
        customer, DOMAIN, "agent", keys, window()
    ) == await oracle.latest_subject_points(customer, DOMAIN, "agent", keys, window())
    for limit in (0, 2, 10):
        assert await store.newest_subject_points(
            customer, DOMAIN, window(), limit
        ) == await oracle.newest_subject_points(customer, DOMAIN, window(), limit)


async def check_bounds_are_refused(store: Any) -> None:
    customer = _customer()
    with pytest.raises(InvalidSchemaError):
        await store.query(customer, DOMAIN, "cost", "day", window(), max_series=0, max_points=1)
    with pytest.raises(InvalidSchemaError):
        await store.query(
            customer, DOMAIN, "cost", "hour", window(24 * 15), max_series=1, max_points=1
        )


async def check_status_is_per_customer(store: Any) -> None:
    one, two = _customer(), _customer()
    assert await store.status(one) is None
    status = AggregateStatus(customer_id=one, watermark="2026-11-14T10:00:00.000000Z")
    await store.put_status(status)
    assert await store.status(one) == status
    assert await store.status(two) is None


async def check_prune_honours_both_cutoffs(store: Any) -> None:
    customer, other = _customer(), _customer()
    for owner in (customer, other):
        await store.put_contribution(contribution(owner, "c-old", "2026-11-01T10:00:00.000000Z"))
        await store.put_contribution(contribution(owner, "c-new"))
        await store.replace_bucket(
            owner, DOMAIN, "hour", format_bucket(NOW), [point(owner, "agent:a")]
        )
        old = format_bucket(NOW - timedelta(hours=3))
        await store.replace_bucket(owner, DOMAIN, "hour", old, [point(owner, "agent:a", 3)])
        await store.put_status(AggregateStatus(customer_id=owner))
    removed = await store.prune(
        customer, day_cutoff=date(2026, 11, 10), hour_cutoff=NOW - timedelta(hours=1)
    )
    assert removed == 2
    assert await store.get_contribution(customer, "c-old") is None
    assert await store.get_contribution(customer, "c-new") is not None
    assert await store.get_contribution(other, "c-old") is not None
    for owner, count in ((customer, 1), (other, 2)):
        found = await store.query(
            owner, DOMAIN, "subject", "hour", window(8), max_series=5, max_points=5
        )
        assert sum(len(series.points) for series in found.series) == count
    assert await store.status(customer) is not None


async def check_customers_and_domains_never_cross(store: Any) -> None:
    one, two = _customer(), _customer()
    await _put(store, one, [point(one, "agent:a")])
    await store.put_contribution(contribution(one, "c-1"))
    assert await store.get_contribution(two, "c-1") is None
    await store.delete_contribution(two, "c-1")
    await store.replace_bucket(two, DOMAIN, "hour", format_bucket(NOW), [])
    assert await store.get_contribution(one, "c-1") is not None
    for customer, domain, expected in ((one, DOMAIN, 1), (two, DOMAIN, 0), (one, "dom-b", 0)):
        found = await store.query(
            customer, domain, "subject", "hour", window(), max_series=5, max_points=5
        )
        assert len(found.series) == expected
    assert await store.list_contributions(two, DOMAIN, DAY) == []


CHECKS = {
    name.removeprefix("check_"): check
    for name, check in list(globals().items())
    if name.startswith("check_")
}
