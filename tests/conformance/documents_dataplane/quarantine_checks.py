"""Checks every ``CandidateQuarantine`` must pass. ``world`` is ``(sink, read)`` where
``read(customer_id, domain_id)`` returns the stored records."""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime
from typing import Any

from neurosphere_workers.projections.catalog.quarantine import (
    REASON_ENTITY_COLLISION,
    REASON_OUT_OF_SCOPE,
    CandidateQuarantineRecord,
)


def _customer() -> str:
    return f"c{uuid.uuid4().hex[:12]}"


def record(customer: str, reason: str = REASON_OUT_OF_SCOPE) -> CandidateQuarantineRecord:
    return CandidateQuarantineRecord(
        id=f"{customer}-edge",
        reason=reason,
        relation_type="calls",
        source_id="a",
        target_id="b",
        cloud="commercial",
        customer_id=customer,
        domain_id="dom-a",
        rule="scope",
        quarantined_at=datetime(2026, 10, 1, tzinfo=UTC),
    )


async def check_a_replay_leaves_one_record(world: Any) -> None:
    sink, read = world
    customer = _customer()
    await sink.write(record(customer))
    await sink.write(record(customer))
    await sink.write(record(customer, REASON_ENTITY_COLLISION))
    assert await read(customer, "dom-a") == [record(customer, REASON_ENTITY_COLLISION)]


async def check_concurrent_writes_leave_one_record(world: Any) -> None:
    sink, read = world
    customer = _customer()
    await asyncio.gather(*(sink.write(record(customer)) for _ in range(6)))
    assert len(await read(customer, "dom-a")) == 1


async def check_records_are_per_customer_and_domain(world: Any) -> None:
    sink, read = world
    one, two = _customer(), _customer()
    await sink.write(record(one))
    await sink.write(record(two, REASON_ENTITY_COLLISION))
    assert await read(one, "dom-a") == [record(one)]
    assert await read(one, "dom-b") == []


CHECKS = {
    name.removeprefix("check_"): check
    for name, check in list(globals().items())
    if name.startswith("check_")
}
