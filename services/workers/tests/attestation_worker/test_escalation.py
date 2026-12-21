"""Non-response: one HITL review per overdue obligation, waive on approval only (criterion 6)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from neurosphere_contracts.risk.v1.attestation import Attestation
from neurosphere_core.catalog.attestation import Obligation, review_item_id_for
from neurosphere_core.errors import ForbiddenError

from .attestation_worker_support import (
    CUSTOMER,
    D1,
    World,
    actor_of,
    add_campaign,
    build_world,
    make_scope,
    person,
)

OVERDUE = datetime(2026, 12, 21, tzinfo=UTC)
ESCALATED = datetime(2026, 12, 28, 1, tzinfo=UTC)
ACTION = "attestation_overdue_review"


async def _escalated() -> World:
    world = build_world()
    await add_campaign(world)
    for when in (OVERDUE, ESCALATED):
        world.clock.now = when
        await world.engine.tick()
    return world


async def _decide(world: World, item_id: str, scope, decision: str) -> None:
    principal = scope.to_contract().principal.principal_id
    await world.hitl.decide(
        item_id,
        str(getattr(principal, "root", principal)),
        actor_of(scope),
        decision,  # type: ignore[arg-type]
        "reviewed",
        None,
        datetime(2026, 12, 29, tzinfo=UTC),
        "corr-decide",
        scope_hash=scope.scope_hash,
    )


async def test_one_review_item_per_overdue_obligation_and_never_a_second() -> None:
    world = await _escalated()
    overdue = await world.stores.attestations.list(CUSTOMER, D1, status="overdue")
    assert len(overdue) == 3
    ids = {s.obligation.meta.review_item_id for s in overdue}
    assert None not in ids and len(ids) == 3
    for stored in overdue:
        item = await world.hitl.get(stored.obligation.meta.review_item_id or "")
        assert item is not None
        assert (item.kind, item.action_kind) == ("recommendation", ACTION)
        assert item.subject_ref.endswith(stored.obligation.attestation_id)
    world.clock.now = datetime(2026, 12, 30, tzinfo=UTC)
    again = await world.engine.tick()
    other = await world.engine_again().tick()
    assert again.escalated == 0 and other.escalated == 0


async def test_a_lost_link_write_adopts_only_the_obligations_own_item() -> None:
    world = build_world()
    await add_campaign(world)
    world.clock.now = OVERDUE
    await world.engine.tick()
    victim = (await world.stores.attestations.list(CUSTOMER, D1, status="overdue"))[0]
    obligation = victim.obligation
    item_id = review_item_id_for(ACTION, CUSTOMER, D1, obligation.attestation_id)
    # The item was opened but the link write was lost.
    await world.hitl.open_item(
        kind="recommendation",
        action_kind=ACTION,
        customer_id=CUSTOMER,
        domain_id=D1,
        subject_ref=f"commercial:{CUSTOMER}:neurosphere:attestation:{obligation.attestation_id}",
        now=ESCALATED,
        correlation_id="corr-x",
        item_id=item_id,
    )
    world.clock.now = ESCALATED
    report = await world.engine.tick()
    assert report.escalated == 3
    linked = await world.stores.attestations.get(CUSTOMER, D1, obligation.attestation_id)
    assert linked is not None and linked.obligation.meta.review_item_id == item_id


async def test_a_foreign_item_under_the_id_is_never_adopted() -> None:
    world = build_world()
    await add_campaign(world)
    world.clock.now = OVERDUE
    await world.engine.tick()
    victim = (await world.stores.attestations.list(CUSTOMER, D1, status="overdue"))[0]
    item_id = review_item_id_for(ACTION, CUSTOMER, D1, victim.obligation.attestation_id)
    await world.hitl.open_item(
        kind="recommendation",
        action_kind=ACTION,
        customer_id=CUSTOMER,
        domain_id=D1,
        subject_ref=f"commercial:{CUSTOMER}:neurosphere:attestation:att-{'0' * 32}",
        now=ESCALATED,
        correlation_id="corr-x",
        item_id=item_id,
    )
    world.clock.now = ESCALATED
    report = await world.engine.tick()
    assert report.skipped.get("review_item_foreign") == 1
    still = await world.stores.attestations.get(CUSTOMER, D1, victim.obligation.attestation_id)
    assert still is not None and still.obligation.meta.review_item_id is None


async def test_an_approval_by_a_curator_waives_exactly_that_obligation() -> None:
    world = await _escalated()
    overdue = await world.stores.attestations.list(CUSTOMER, D1, status="overdue")
    target = overdue[0].obligation
    curator = make_scope("3", [("domain_steward", [D1])])
    await _decide(world, target.meta.review_item_id or "", curator, "approved")
    world.clock.now = datetime(2026, 12, 29, tzinfo=UTC)
    report = await world.engine.tick()
    assert report.waived == 1
    states = {
        s.obligation.attestation_id: s.obligation
        for s in await world.stores.attestations.list(CUSTOMER, D1)
    }
    assert states[target.attestation_id].status == "waived"
    assert states[target.attestation_id].attestation.attested_by is None
    assert states[target.attestation_id].attestation.statement_code is None
    assert sorted(o.status for o in states.values()).count("overdue") == 2
    again = await world.engine.tick()
    assert again.waived == 0


async def test_a_rejection_leaves_it_overdue() -> None:
    world = await _escalated()
    target = (await world.stores.attestations.list(CUSTOMER, D1, status="overdue"))[0].obligation
    curator = make_scope("3", [("domain_steward", [D1])])
    await _decide(world, target.meta.review_item_id or "", curator, "rejected")
    world.clock.now = datetime(2026, 12, 29, tzinfo=UTC)
    report = await world.engine.tick()
    assert report.waived == 0
    kept = await world.stores.attestations.get(CUSTOMER, D1, target.attestation_id)
    assert kept is not None
    assert kept.obligation.status == "overdue" and kept.obligation.meta.review_state == "rejected"


async def test_the_accountable_person_cannot_decide_their_own_review() -> None:
    world = await _escalated()
    overdue = await world.stores.attestations.list(CUSTOMER, D1, status="overdue")
    mine = next(
        s.obligation for s in overdue if s.obligation.meta.owner_person_ids == (person("1"),)
    )
    owner_curator = make_scope("1", [("domain_steward", [D1])])
    with pytest.raises(ForbiddenError) as caught:
        await _decide(world, mine.meta.review_item_id or "", owner_curator, "approved")
    assert caught.value.reason == "self_approval_forbidden"


async def test_an_approval_that_slipped_past_is_refused_at_apply_time() -> None:
    world = await _escalated()
    overdue = await world.stores.attestations.list(CUSTOMER, D1, status="overdue")
    mine = next(
        s.obligation for s in overdue if s.obligation.meta.owner_person_ids == (person("1"),)
    )
    # Simulate a policy that did not bar the maker: forget the maker on the stored item.
    item = await world.hitl.get(mine.meta.review_item_id or "")
    assert item is not None
    owner_scope = make_scope("1", [("domain_steward", [D1])])
    store = world.hitl.store
    cleared = item.model_copy(update={"maker_principal_id": None})
    store._items[item.item_id] = cleared.model_dump_json()  # type: ignore[attr-defined]
    await _decide(world, item.item_id, owner_scope, "approved")
    world.clock.now = datetime(2026, 12, 29, tzinfo=UTC)
    report = await world.engine.tick()
    assert report.waived == 0 and report.skipped.get("self_review_refused") == 1
    kept = await world.stores.attestations.get(CUSTOMER, D1, mine.attestation_id)
    assert kept is not None and kept.obligation.status == "overdue"


async def test_attesting_after_escalation_beats_a_later_approval() -> None:
    world = await _escalated()
    target = (await world.stores.attestations.list(CUSTOMER, D1, status="overdue"))[0]
    body = {
        **target.obligation.attestation.model_dump(mode="json"),
        "status": "attested",
        "statement_code": "still_owned",
        "attested_by": person("1"),
        "attested_at": "2026-12-28T12:00:00Z",
    }
    sealed = Obligation(attestation=Attestation.model_validate(body), meta=target.obligation.meta)
    await world.stores.attestations.replace(sealed, if_match=target.etag)
    curator = make_scope("3", [("domain_steward", [D1])])
    await _decide(world, target.obligation.meta.review_item_id or "", curator, "approved")
    world.clock.now = datetime(2026, 12, 29, tzinfo=UTC)
    await world.engine.tick()
    final = await world.stores.attestations.get(CUSTOMER, D1, target.obligation.attestation_id)
    assert final is not None and final.obligation.status == "attested"


async def test_audit_names_ids_and_reason_codes_only() -> None:
    world = await _escalated()
    text = world.audit_text()
    assert "attestation.overdue" in text and "attestation.escalate" in text
    assert "Quarterly" not in text
