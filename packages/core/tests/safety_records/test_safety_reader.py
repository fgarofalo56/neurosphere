"""PRP-131 item 1: ``SafetyEvaluationReader`` answers by the caller's own scope."""

from __future__ import annotations

from neurosphere_core.evaluation.safety import NO_SAFETY_RECORD, SafetyEvaluationReader

from .safety_world import (
    AUDITOR,
    DEPLOY_A,
    DOMAIN_A,
    EXPIRED,
    OUTSIDER,
    STEWARD,
    VERSION_A,
    VIEWER,
    build_world,
    clock,
    request,
)


async def test_latest_orders_by_performed_at_not_by_recording_order() -> None:
    world = build_world()
    await world.service.record(
        STEWARD,
        DOMAIN_A,
        VERSION_A,
        request(performed_at="2026-11-20T00:00:00Z"),
        correlation_id="c1",
    )
    await world.service.record(
        STEWARD,
        DOMAIN_A,
        VERSION_A,
        request(performed_at="2026-10-01T00:00:00Z"),
        correlation_id="c2",
    )
    latest = await world.service.reader.latest_for(VIEWER, VERSION_A)
    assert latest.reason is None and latest.record is not None
    assert latest.record.performed_at.root == "2026-11-20T00:00:00Z"
    listed = await world.service.reader.list_for(VIEWER, VERSION_A, limit=1)
    assert len(listed.items) == 1 and listed.truncated


async def test_none_with_a_reason_when_nothing_is_visible() -> None:
    world = build_world()
    await world.service.record(STEWARD, DOMAIN_A, VERSION_A, request(), correlation_id="c1")
    empty = await world.service.reader.latest_for(VIEWER, DEPLOY_A)
    assert empty.record is None and empty.reason == NO_SAFETY_RECORD
    # Out of scope, no data.read (auditor), expired: the same answer as "no record".
    for scope in (OUTSIDER, AUDITOR, EXPIRED):
        hidden = await world.service.reader.latest_for(scope, VERSION_A)
        assert (hidden.record, hidden.reason) == (None, NO_SAFETY_RECORD)
    named = await world.service.reader.latest_for(OUTSIDER, VERSION_A, domain_id=DOMAIN_A)
    assert named.record is None and named.reason == NO_SAFETY_RECORD


async def test_a_reader_honours_expiry_at_read_time() -> None:
    world = build_world()
    await world.service.record(STEWARD, DOMAIN_A, VERSION_A, request(), correlation_id="c1")
    reader = SafetyEvaluationReader(world.store, clock=clock)
    assert (await reader.latest_for(STEWARD, VERSION_A)).record is not None
    assert (await reader.latest_for(EXPIRED, VERSION_A)).record is None
