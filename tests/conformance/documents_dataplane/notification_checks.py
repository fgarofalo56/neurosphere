"""Checks every notification ``OutboxStore`` must pass, with the ``Outbox`` state machine over it.
``world`` is the store."""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from neurosphere_core.errors import StaleVersionError
from neurosphere_core.notifications.models import NotificationDelivery, RetryPolicy
from neurosphere_core.notifications.outbox import Outbox, format_timestamp

T0 = datetime(2026, 11, 26, 12, 0, tzinfo=UTC)


def _customer() -> str:
    return f"c{uuid.uuid4().hex[:12]}"


def delivery(customer: str, seconds: int = 0, **overrides: Any) -> NotificationDelivery:
    stamp = format_timestamp(T0 + timedelta(seconds=seconds))
    doc: dict[str, Any] = {
        "schema_version": "1.0.0",
        "notification_id": str(uuid.uuid4()),
        "cloud": "commercial",
        "customer_id": customer,
        "domain_id": f"commercial:{customer}:core:domain:a",
        "channel_id": "chan-1",
        "subscription_id": "sub-1",
        "event_class": "hitl_item_assigned",
        "severity": "medium",
        "subject": {
            "canonical_id": f"commercial:{customer}:core:review_item:r-1",
            "entity_type": "review_item",
        },
        "title": "A review item was assigned",
        "link": "/reviews/r-1",
        "correlation_id": str(uuid.uuid4()),
        "dedup_key": "sha256:" + uuid.uuid4().hex * 2,
        "status": "pending",
        "attempts": 0,
        "next_attempt_at": stamp,
        "created_at": stamp,
    }
    doc.update(overrides)
    return NotificationDelivery.model_validate({k: v for k, v in doc.items() if v is not None})


async def check_create_if_absent_returns_the_existing_row(store: Any) -> None:
    customer = _customer()
    one = delivery(customer)
    results = await asyncio.gather(*(store.create_if_absent(one) for _ in range(6)))
    assert [created for _, created in results].count(True) == 1
    assert {entry.delivery.notification_id.root for entry, _ in results} == {
        one.notification_id.root
    }
    assert (await store.get(customer, one.notification_id.root)).delivery == one
    assert await store.get(_customer(), one.notification_id.root) is None


async def check_replace_is_a_compare_and_swap(store: Any) -> None:
    customer = _customer()
    entry, _ = await store.create_if_absent(delivery(customer))
    changed = await store.replace(entry, entry.delivery)
    assert changed.etag != entry.etag
    with pytest.raises(StaleVersionError) as lost:
        await store.replace(entry, entry.delivery)
    assert lost.value.reason == "etag_mismatch"
    with pytest.raises(StaleVersionError):
        await store.replace(changed, delivery(customer))  # no such row


async def check_only_one_worker_claims_and_attempts_are_capped(store: Any) -> None:
    customer = _customer()
    now = [T0]
    outbox = Outbox(store, clock=lambda: now[0], lease_seconds=60)
    await store.create_if_absent(delivery(customer))
    due = await store.due(now=now[0], limit=10, customer_id=customer)
    claims = await asyncio.gather(*(outbox.claim(due[0]) for _ in range(5)))
    won = [c for c in claims if c is not None]
    assert len(won) == 1
    assert won[0].delivery.attempts == 1
    assert await store.due(now=now[0], limit=10, customer_id=customer) == []
    now[0] = T0 + timedelta(seconds=61)  # the lease of a dead worker ran out
    reclaimed = await outbox.claim((await store.due(now=now[0], limit=1, customer_id=customer))[0])
    assert reclaimed is not None and reclaimed.delivery.attempts == 2
    policy = RetryPolicy(max_attempts=2)
    failed = await outbox.mark_attempt_failed(
        reclaimed, reason="http_500", retryable=True, policy=policy
    )
    assert failed is not None and failed.delivery.status == "failed"
    assert await store.last_error_code(customer, "chan-1") == "http_500"
    assert await store.count_deliveries(customer, channel_id="chan-1", status="failed") == 1
    assert await store.count_deliveries(customer, channel_id="chan-2", status="failed") == 0


async def check_due_is_ordered_bounded_and_scoped(store: Any) -> None:
    one, two = _customer(), _customer()
    rows = [delivery(one, seconds) for seconds in (30, 10, 20, 4000)]
    rows.append(delivery(one, 5, status="delivered", next_attempt_at=None))
    for row in [*rows, delivery(two, 1)]:
        await store.create_if_absent(row)
    due = await store.due(now=T0 + timedelta(seconds=100), limit=10, customer_id=one)
    assert [e.delivery.notification_id.root for e in due] == [
        rows[n].notification_id.root for n in (1, 2, 0)
    ]
    assert len(await store.due(now=T0 + timedelta(seconds=100), limit=2, customer_id=one)) == 2
    everyone = await store.due(now=T0 + timedelta(seconds=100), limit=500)
    assert {one, two} <= {e.delivery.customer_id.root for e in everyone}


async def check_dedup_window_and_listing(store: Any) -> None:
    customer = _customer()
    old, new = delivery(customer, 0), delivery(customer, 100)
    old = delivery(customer, 0, dedup_key=new.dedup_key)
    for row in (old, new):
        await store.create_if_absent(row, dedup_window_seconds=3600)
    found = await store.find_by_dedup(customer, new.dedup_key, since=T0)
    assert found.delivery in (old, new)  # the oldest on Cosmos and PostgreSQL
    later = await store.find_by_dedup(customer, new.dedup_key, since=T0 + timedelta(seconds=1))
    assert later.delivery == new
    assert await store.find_by_dedup(_customer(), new.dedup_key, since=T0) is None
    assert await store.find_by_dedup(customer, "sha256:none", since=T0) is None
    listed = await store.list_deliveries(customer)
    assert [e.delivery for e in listed] == [old, new]
    newest = await store.list_deliveries(customer, newest_first=True, limit=1)
    assert [e.delivery for e in newest] == [new]
    assert await store.list_deliveries(customer, status="failed") == []
    assert await store.list_deliveries(customer, channel_id="other") == []
    assert await store.last_error_code(customer, "chan-1") is None


CHECKS = {
    name.removeprefix("check_"): check
    for name, check in list(globals().items())
    if name.startswith("check_")
}
