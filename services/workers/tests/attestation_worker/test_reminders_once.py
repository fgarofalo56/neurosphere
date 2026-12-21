"""Reminders and overdue: once per obligation, cycle and offset (criterion 5)."""

from __future__ import annotations

from datetime import UTC, datetime

from .attestation_worker_support import CUSTOMER, D1, add_campaign, build_world


async def _tick_at(world, when: datetime):
    world.clock.now = when
    return await world.engine.tick()


async def test_each_offset_is_published_once_and_a_rerun_publishes_nothing() -> None:
    world = build_world()
    await add_campaign(world)
    await _tick_at(world, datetime(2026, 12, 2, tzinfo=UTC))
    assert world.sink.events == []
    seven = await _tick_at(world, datetime(2026, 12, 14, tzinfo=UTC))
    assert seven.reminders == 3
    assert set(world.sink.classes()) == {"attestation_due"}
    assert len(world.sink.events) == 3
    rerun = await _tick_at(world, datetime(2026, 12, 14, 6, tzinfo=UTC))
    other = await world.engine_again().tick()
    assert rerun.reminders == 0 and other.reminders == 0
    assert len(world.sink.events) == 3
    await _tick_at(world, datetime(2026, 12, 19, 12, tzinfo=UTC))
    assert len(world.sink.events) == 6
    keys = {e.dedup_key for e in world.sink.events}
    assert len(keys) == 6 and all(":due:" in k for k in keys)


async def test_past_due_marks_overdue_with_one_higher_severity_event() -> None:
    world = build_world()
    await add_campaign(world)
    await _tick_at(world, datetime(2026, 12, 21, tzinfo=UTC))
    found = await world.stores.attestations.list(CUSTOMER, D1, status="overdue")
    assert len(found) == 3
    overdue = [e for e in world.sink.events if e.event_class == "attestation_overdue"]
    assert len(overdue) == 3 and {e.severity for e in overdue} == {"high"}
    assert {e.severity for e in world.sink.events if e.event_class == "attestation_due"} <= {
        "medium"
    }
    again = await _tick_at(world, datetime(2026, 12, 21, 6, tzinfo=UTC))
    assert again.overdue == 0
    assert len([e for e in world.sink.events if e.event_class == "attestation_overdue"]) == 3


async def test_a_lost_overdue_write_republishes_harmlessly_and_still_converges() -> None:
    world = build_world()
    await add_campaign(world)
    real = world.stores.attestations.replace
    state = {"fail": True}

    async def flaky(obligation, *, if_match):
        if state["fail"] and obligation.status == "overdue":
            raise RuntimeError("store hiccup")
        return await real(obligation, if_match=if_match)

    world.stores.attestations.replace = flaky  # type: ignore[method-assign]
    first = await _tick_at(world, datetime(2026, 12, 21, tzinfo=UTC))
    assert first.failures == 3 and first.overdue == 0
    state["fail"] = False
    second = await _tick_at(world, datetime(2026, 12, 21, 1, tzinfo=UTC))
    assert second.overdue == 3
    assert len([e for e in world.sink.events if e.event_class == "attestation_overdue"]) == 3


async def test_notifications_carry_ids_titles_and_links_only() -> None:
    world = build_world()
    await add_campaign(world, title="Jane Roe quarterly")
    await _tick_at(world, datetime(2026, 12, 21, tzinfo=UTC))
    for event in world.sink.events:
        text = repr(event)
        assert "Jane" not in text and "Quarterly" not in text
        assert event.link.startswith("/attestations?")
        assert event.subject.entity_type == "attestation"
        assert event.domain_id == D1
