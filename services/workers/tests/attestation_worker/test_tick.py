"""Materialization: one obligation per subject per cycle, idempotent, racing-safe (criterion 1)."""

from __future__ import annotations

import asyncio

from .attestation_worker_support import (
    CUSTOMER,
    D1,
    D2,
    WORKER,
    add_campaign,
    agent_fact,
    build_world,
    person_owner,
)


async def test_one_pending_obligation_per_matching_subject_with_a_due_date() -> None:
    world = build_world()
    await add_campaign(world)
    report = await world.engine.tick()
    assert report.materialized == 3
    found = await world.stores.attestations.list(CUSTOMER, D1)
    assert {s.obligation.status for s in found} == {"pending"}
    assert {s.obligation.attestation.due_at.root for s in found} == {"2026-12-20T00:00:00Z"}


async def test_a_rerun_and_a_second_worker_create_none() -> None:
    world = build_world()
    await add_campaign(world)
    await world.engine.tick()
    again = await world.engine.tick()
    other = await world.engine_again().tick()
    assert again.materialized == 0 and other.materialized == 0
    assert len(await world.stores.attestations.list(CUSTOMER, D1)) == 3


async def test_two_workers_racing_create_exactly_one_each() -> None:
    world = build_world()
    await add_campaign(world)
    reports = await asyncio.gather(world.engine.tick(), world.engine_again().tick())
    assert sum(r.materialized for r in reports) == 3
    assert len(await world.stores.attestations.list(CUSTOMER, D1)) == 3


async def test_a_failed_create_leaves_nothing_that_blocks_a_retry() -> None:
    world = build_world()
    await add_campaign(world)
    real = world.stores.attestations.create
    calls = {"n": 0}

    async def flaky(obligation):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("store hiccup")
        return await real(obligation)

    world.stores.attestations.create = flaky  # type: ignore[method-assign]
    first = await world.engine.tick()
    assert first.failures == 1 and first.materialized == 2
    second = await world.engine.tick()
    assert second.materialized == 1
    assert len(await world.stores.attestations.list(CUSTOMER, D1)) == 3


async def test_subjects_outside_the_campaign_domain_and_scope_are_never_selected() -> None:
    other = agent_fact("elsewhere", person_owner("p1", "1"), domain=D2)
    world = build_world([agent_fact("bot-1", person_owner("p1", "1")), other])
    await add_campaign(world)
    await add_campaign(world, campaign_id="q2", domain_id=D2)
    report = await world.engine.tick()
    # The worker scope holds D1 only: the D2 campaign is never read, its subject never planned.
    assert report.materialized == 1
    assert await world.stores.attestations.list(CUSTOMER, D2) == []
    assert WORKER.allowed_domains == (D1,)


async def test_draft_and_closed_campaigns_materialize_nothing() -> None:
    world = build_world()
    await add_campaign(world, campaign_id="d1", status="draft", activated_at=None)
    await add_campaign(world, campaign_id="c1", status="closed", closed_at="2026-12-02T00:00:00Z")
    assert (await world.engine.tick()).materialized == 0


async def test_a_budget_overrun_is_a_reason_code_not_a_crash() -> None:
    world = build_world(subject_budget=1)
    await add_campaign(world)
    report = await world.engine.tick()
    assert report.truncated_reason == "subject_budget"
    assert report.materialized == 1


async def test_a_scope_for_another_customer_does_nothing() -> None:
    world = build_world(customer_id="globex")
    await add_campaign(world)
    report = await world.engine.tick()
    assert report.skipped == {"worker_scope_customer_mismatch": 1}
    assert report.materialized == 0
