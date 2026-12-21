"""The owner stamp and the retire request (criteria 4 and 6 of the PRP)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from neurosphere_contracts.risk.v1.attestation import Attestation
from neurosphere_core.catalog.attestation import Obligation, OwnerFact, SubjectFact

from .attestation_worker_support import (
    CURATOR,
    CUSTOMER,
    D1,
    World,
    add_campaign,
    build_world,
    owner_entity,
    person,
)

NOW = datetime(2026, 12, 10, tzinfo=UTC)


def _owner_fact(name: str, char: str) -> SubjectFact:
    owner_id = f"commercial:{CUSTOMER}:foundry:owner:{name}"
    return SubjectFact(
        subject_id=owner_id,
        subject_type="owner",
        domain_id=D1,
        active=True,
        tags=(),
        owners=(OwnerFact(owner_id, "person", person(char), True),),
    )


async def _attested_owner(world: World, name: str, statement: str, at: str) -> str:
    made = await add_campaign(world, attestation_kind="owner_recertification", valid_for_days=100)
    assert made.campaign.valid_for_days == 100
    world.clock.now = datetime(2026, 12, 2, tzinfo=UTC)
    await world.engine.tick()
    pending = await world.stores.attestations.list(CUSTOMER, D1, status="pending")
    target = pending[0]
    body = {
        **target.obligation.attestation.model_dump(mode="json"),
        "status": "attested",
        "statement_code": statement,
        "attested_by": person("1"),
        "attested_at": at,
    }
    await world.stores.attestations.replace(
        Obligation(attestation=Attestation.model_validate(body), meta=target.obligation.meta),
        if_match=target.etag,
    )
    return target.obligation.subject_id


async def test_still_owned_stamps_the_owner_record_once() -> None:
    world = build_world([_owner_fact("p1", "1")])
    await world.catalog.create_entity(CURATOR, owner_entity("p1", "1"))
    owner_id = await _attested_owner(world, "p1", "still_owned", "2026-12-05T08:00:00Z")
    world.clock.now = NOW
    report = await world.engine.tick()
    assert report.stamped == 1
    owner: Any = await world.catalog.get_entity(CURATOR, owner_id)
    assert owner is not None
    assert owner.recertified_at is not None and owner.recertified_at.root == "2026-12-05T08:00:00Z"
    assert owner.recertify_by is not None and owner.recertify_by.root == "2027-03-15T08:00:00Z"
    version = owner.version.root
    again = await world.engine.tick()
    assert again.stamped == 0
    unchanged = await world.catalog.get_entity(CURATOR, owner_id)
    assert unchanged is not None and unchanged.version.root == version


async def test_a_newer_manual_recertification_is_left_alone() -> None:
    world = build_world([_owner_fact("p1", "1")])
    await world.catalog.create_entity(
        CURATOR, owner_entity("p1", "1", recertified_at="2026-12-09T00:00:00Z")
    )
    await _attested_owner(world, "p1", "still_owned", "2026-12-05T08:00:00Z")
    world.clock.now = NOW
    assert (await world.engine.tick()).stamped == 0


async def test_an_inactive_owner_is_skipped_and_retire_requested_stamps_nothing() -> None:
    world = build_world([_owner_fact("p1", "1")])
    await world.catalog.create_entity(
        CURATOR, owner_entity("p1", "1", lifecycle_status="deprecated")
    )
    await _attested_owner(world, "p1", "still_owned", "2026-12-05T08:00:00Z")
    world.clock.now = NOW
    report = await world.engine.tick()
    assert report.stamped == 0 and report.skipped.get("owner_not_active") == 1

    retire = build_world([_owner_fact("p1", "1")])
    await retire.catalog.create_entity(CURATOR, owner_entity("p1", "1"))
    owner_id = await _attested_owner(retire, "p1", "retire_requested", "2026-12-05T08:00:00Z")
    retire.clock.now = NOW
    report = await retire.engine.tick()
    assert report.stamped == 0 and report.retire_reviews == 1
    owner: Any = await retire.catalog.get_entity(CURATOR, owner_id)
    assert owner is not None and owner.recertified_at is None
    assert owner.lifecycle_status.root == "active"


async def test_retire_requested_notifies_and_opens_one_review_without_a_lifecycle_change() -> None:
    world = build_world()
    await add_campaign(world)
    world.clock.now = datetime(2026, 12, 2, tzinfo=UTC)
    await world.engine.tick()
    target = (await world.stores.attestations.list(CUSTOMER, D1, status="pending"))[0]
    body = {
        **target.obligation.attestation.model_dump(mode="json"),
        "status": "attested",
        "statement_code": "retire_requested",
        "attested_by": person("1"),
        "attested_at": "2026-12-05T08:00:00Z",
    }
    await world.stores.attestations.replace(
        Obligation(attestation=Attestation.model_validate(body), meta=target.obligation.meta),
        if_match=target.etag,
    )
    world.clock.now = NOW
    first = await world.engine.tick()
    second = await world.engine.tick()
    other = await world.engine_again().tick()
    assert first.retire_reviews == 1 and second.retire_reviews == 0 and other.retire_reviews == 0
    retire_events = [e for e in world.sink.events if e.title.startswith("Retirement requested")]
    assert len(retire_events) == 1
    sealed = await world.stores.attestations.get(CUSTOMER, D1, target.obligation.attestation_id)
    assert sealed is not None and sealed.obligation.status == "attested"


async def test_the_stamp_never_writes_an_entity_that_is_not_an_owner() -> None:
    # tests/security/platform_control/test_pc_security_writers.py allows this writer only
    # because it can touch nothing but an owner record: an agent subject is skipped unwritten.
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from neurosphere_workers.attestation.stamp import CatalogOwnerStamper

    catalog = AsyncMock()
    catalog.get_entity.return_value = SimpleNamespace(
        entity_type="agent", domain_id=D1, lifecycle_status="active"
    )
    record = SimpleNamespace(
        status="attested",
        statement_code="still_owned",
        attestation_kind="owner_recertification",
        attested_at=SimpleNamespace(root="2026-12-05T08:00:00Z"),
        subject_id=f"commercial:{CUSTOMER}:foundry:agent:a1",
    )
    obligation: Any = SimpleNamespace(attestation=record, domain_id=D1)
    result = await CatalogOwnerStamper(catalog).stamp(CURATOR, obligation, 100, NOW)
    assert result == "skipped"
    catalog.update_entity.assert_not_called()
