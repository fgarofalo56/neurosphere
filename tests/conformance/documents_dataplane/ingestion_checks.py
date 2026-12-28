"""Checks every accepted-marker and watermark store must pass. ``world`` is
``(markers, watermarks)``."""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from neurosphere_workers.ingestion.models import EventKey

T0 = datetime(2026, 10, 1, 12, 0, tzinfo=UTC)


def _customer() -> str:
    return f"c{uuid.uuid4().hex[:12]}"


async def check_mark_accepted_is_true_once(world: Any) -> None:
    markers, _ = world
    key = EventKey(_customer(), "src/1", "evt-1")
    assert await markers.is_accepted(key) is False
    assert await markers.mark_accepted(key) is True
    assert await markers.mark_accepted(key) is False
    assert await markers.is_accepted(key) is True


async def check_concurrent_marks_have_one_winner(world: Any) -> None:
    markers, _ = world
    key = EventKey(_customer(), "src", "evt-1")
    results = await asyncio.gather(*(markers.mark_accepted(key) for _ in range(8)))
    assert results.count(True) == 1


async def check_markers_are_per_customer_and_source(world: Any) -> None:
    markers, _ = world
    one, two = _customer(), _customer()
    assert await markers.mark_accepted(EventKey(one, "src", "evt"))
    assert await markers.is_accepted(EventKey(two, "src", "evt")) is False
    assert await markers.is_accepted(EventKey(one, "other", "evt")) is False
    assert await markers.mark_accepted(EventKey(two, "src", "evt"))


async def check_watermark_is_monotonic(world: Any) -> None:
    _, watermarks = world
    customer = _customer()
    assert await watermarks.get(customer, "src/a?b") is None
    assert await watermarks.advance(customer, "src/a?b", T0) == T0
    later = T0 + timedelta(seconds=5)
    assert await watermarks.advance(customer, "src/a?b", later) == later
    assert await watermarks.advance(customer, "src/a?b", T0) == later
    assert await watermarks.get(customer, "src/a?b") == later


async def check_concurrent_advances_keep_the_maximum(world: Any) -> None:
    _, watermarks = world
    customer = _customer()
    moments = [T0 + timedelta(seconds=n) for n in (3, 7, 1, 6, 2, 5, 0, 4)]
    results = await asyncio.gather(*(watermarks.advance(customer, "src", m) for m in moments))
    assert await watermarks.get(customer, "src") == max(moments)
    assert all(result >= moment for result, moment in zip(results, moments, strict=True))


async def check_watermarks_are_per_customer_and_source(world: Any) -> None:
    _, watermarks = world
    one, two = _customer(), _customer()
    await watermarks.advance(one, "src", T0)
    assert await watermarks.get(two, "src") is None
    assert await watermarks.get(one, "other") is None


CHECKS = {
    name.removeprefix("check_"): check
    for name, check in list(globals().items())
    if name.startswith("check_")
}
