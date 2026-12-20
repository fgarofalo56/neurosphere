"""Attesting: accountability, sealing, corrections, maker rule (PRP-130 criteria 2, 3, 9)."""

from __future__ import annotations

import pytest
from neurosphere_core.errors import (
    ForbiddenError,
    InvalidSchemaError,
    NotFoundError,
    StaleVersionError,
)

from .attestation_world import (
    D1,
    D2,
    EXPIRED,
    OUTSIDER,
    OWNER1,
    OWNER2,
    SERVICE,
    STEWARD,
    STEWARD2,
    VIEWER,
    World,
    build_world,
    person,
    seed_obligations,
)

CORR = "corr-test"


async def _attest(
    world: World, scope, ids: dict[str, str], name: str, statement="still_owned", **kw
):
    stored = await world.stores.attestations.get("acme", D1, ids[name])
    assert stored is not None
    return await world.service.attest(
        scope,
        D1,
        ids[name],
        statement,
        kw.pop("evidence_ids", ()),
        if_match=kw.pop("if_match", stored.etag),
        correlation_id=CORR,
        **kw,
    )


async def test_the_person_owner_attests_and_the_attestor_is_server_derived() -> None:
    world = await build_world()
    ids = await seed_obligations(world)
    done = await _attest(world, OWNER1, ids, "bot-1")
    record = done.obligation.attestation
    assert record.status == "attested" and record.statement_code == "still_owned"
    assert record.attested_by is not None and record.attested_by.root == person("1")
    assert record.attested_at is not None
    assert done.obligation.meta.owner_person_ids == (person("1"),)


async def test_a_second_attestation_and_a_retry_cannot_overwrite_or_double_count() -> None:
    world = await build_world()
    ids = await seed_obligations(world)
    stored = await world.stores.attestations.get("acme", D1, ids["bot-1"])
    assert stored is not None
    first = await _attest(world, OWNER1, ids, "bot-1")
    for scope in (OWNER1,):
        with pytest.raises(StaleVersionError) as caught:
            await world.service.attest(
                scope,
                D1,
                ids["bot-1"],
                "still_needed",
                (),
                if_match=first.etag,
                correlation_id=CORR,
            )
        assert caught.value.reason == "attestation_sealed"
    with pytest.raises(ForbiddenError):  # a non-owner learns nothing about the ETag or state
        await world.service.attest(
            STEWARD, D1, ids["bot-1"], "still_needed", (), if_match="x", correlation_id=CORR
        )
    # A retry with the ORIGINAL (stale) ETag, as after a lost write, is refused the same way.
    with pytest.raises(StaleVersionError):
        await world.service.attest(
            OWNER1,
            D1,
            ids["bot-1"],
            "still_owned",
            (),
            if_match=stored.etag,
            correlation_id=CORR,
        )
    again = await world.stores.attestations.get("acme", D1, ids["bot-1"])
    assert again is not None and again.etag == first.etag
    attested = await world.stores.attestations.list("acme", D1, status="attested")
    assert len(attested) == 1


async def test_a_correction_is_a_new_record_naming_the_earlier_one() -> None:
    world = await build_world()
    ids = await seed_obligations(world)
    first = await _attest(world, OWNER1, ids, "bot-1")
    fixed = await world.service.attest(
        OWNER1,
        D1,
        ids["bot-1"],
        "retire_requested",
        ("ticket-1",),
        correct=True,
        if_match=first.etag,
        correlation_id=CORR,
    )
    record = fixed.obligation.attestation
    assert record.attestation_id.root != ids["bot-1"]
    evidence = [e.root for e in record.evidence_ids]
    assert evidence[0] == ids["bot-1"] and "ticket-1" in evidence
    assert fixed.obligation.meta.corrects == ids["bot-1"]
    original = await world.stores.attestations.get("acme", D1, ids["bot-1"])
    assert original is not None and original.etag == first.etag
    assert original.obligation.attestation.statement_code == "still_owned"
    second = await world.service.attest(
        OWNER1,
        D1,
        ids["bot-1"],
        "still_needed",
        (),
        correct=True,
        if_match=first.etag,
        correlation_id=CORR,
    )
    assert second.obligation.attestation_id != record.attestation_id


async def test_nothing_to_correct_on_an_open_obligation() -> None:
    world = await build_world()
    ids = await seed_obligations(world)
    with pytest.raises(StaleVersionError) as caught:
        await _attest(world, OWNER1, ids, "bot-1", correct=True)
    assert caught.value.reason == "attestation_nothing_to_correct"


@pytest.mark.parametrize("scope", [VIEWER, OWNER2, STEWARD, OUTSIDER, EXPIRED])
async def test_anyone_else_is_denied_for_a_person_owned_agent(scope) -> None:
    world = await build_world()
    ids = await seed_obligations(world)
    with pytest.raises(ForbiddenError):
        await _attest(world, scope, ids, "bot-1")
    still = await world.stores.attestations.get("acme", D1, ids["bot-1"])
    assert still is not None and still.obligation.status == "pending"


async def test_a_curator_attests_for_a_group_owned_agent_but_not_the_maker() -> None:
    world = await build_world()
    ids = await seed_obligations(world)
    # bot-3's maker is the steward (person 3), and its only owner is a group: the maker cannot
    # be the sole attestor while a different owner exists.
    with pytest.raises(ForbiddenError) as caught:
        await _attest(world, STEWARD, ids, "bot-3")
    assert caught.value.reason == "maker_cannot_self_attest"
    done = await _attest(world, STEWARD2, ids, "bot-3", statement="config_reviewed")
    assert done.obligation.attestation.status == "attested"


async def test_no_active_owner_means_nobody_can_attest() -> None:
    world = await build_world()
    ids = await seed_obligations(world)
    with pytest.raises(ForbiddenError) as caught:
        await _attest(world, STEWARD2, ids, "bot-4")
    assert caught.value.reason == "attestation_no_accountable_owner"


async def test_the_maker_owner_may_attest_when_sole_owner_and_not_when_shared() -> None:
    world = await build_world()
    ids = await seed_obligations(world)
    await _attest(world, OWNER1, ids, "bot-1")  # maker 1, sole owner
    with pytest.raises(ForbiddenError) as caught:
        await _attest(world, OWNER1, ids, "bot-2")  # maker 1, owner 2 also exists
    assert caught.value.reason == "maker_cannot_self_attest"
    done = await _attest(world, OWNER2, ids, "bot-2")
    assert done.obligation.attestation.attested_by is not None
    assert done.obligation.attestation.attested_by.root == person("2")


async def test_an_owner_record_is_attested_by_the_person_it_names_or_a_curator() -> None:
    world = await build_world()
    ids = await seed_obligations(world, kind="owner_recertification", campaign_id="owners")
    assert set(ids) == {"person-1", "person-2", "group-1"}
    with pytest.raises(ForbiddenError):
        await _attest(world, OWNER2, ids, "person-1")
    with pytest.raises(InvalidSchemaError) as caught:
        await _attest(world, OWNER1, ids, "person-1", statement="still_needed")
    assert caught.value.reason == "attestation_statement_not_allowed"
    await _attest(world, OWNER1, ids, "person-1")
    await _attest(world, STEWARD, ids, "group-1")


async def test_a_foreign_id_is_the_same_404_as_a_missing_one_with_a_denial() -> None:
    world = await build_world()
    ids = await seed_obligations(world)
    with pytest.raises(NotFoundError) as foreign:
        await world.service.attest(
            OUTSIDER, D2, ids["bot-1"], "still_owned", (), if_match='"x"', correlation_id=CORR
        )
    with pytest.raises(NotFoundError) as missing:
        await world.service.attest(
            OUTSIDER, D2, "att-" + "0" * 32, "still_owned", (), if_match='"x"', correlation_id=CORR
        )
    assert foreign.value.reason == missing.value.reason == "attestation_not_found"
    assert "attestation_not_found" in world.audit_text()


async def test_if_match_is_required_and_a_service_principal_cannot_attest() -> None:
    world = await build_world()
    ids = await seed_obligations(world)
    with pytest.raises(StaleVersionError):
        await _attest(world, OWNER1, ids, "bot-1", if_match="")
    with pytest.raises(InvalidSchemaError) as caught:
        await _attest(world, SERVICE, ids, "bot-1")
    assert caught.value.reason == "person_required"


async def test_audit_never_holds_statement_text_names_or_evidence_notes() -> None:
    world = await build_world()
    ids = await seed_obligations(world)
    await _attest(world, OWNER1, ids, "bot-1", evidence_ids=("note-for-jane-roe",))
    with pytest.raises(ForbiddenError):
        await _attest(world, VIEWER, ids, "bot-2")
    text = world.audit_text()
    assert "jane" not in text.lower() and "Quarterly" not in text
    assert "attestation.record" in text


async def test_lists_are_domain_scoped_and_mine_uses_the_server_person() -> None:
    world = await build_world()
    ids = await seed_obligations(world)
    mine = await world.service.list_obligations(OWNER1, D1, mine=True, correlation_id=CORR)
    assert {s.obligation.attestation_id for s in mine} == {ids["bot-1"], ids["bot-2"]}
    curator_view = await world.service.list_obligations(STEWARD, D1, mine=True, correlation_id=CORR)
    assert ids["bot-3"] in {s.obligation.attestation_id for s in curator_view}
    with pytest.raises(ForbiddenError):
        await world.service.list_obligations(OWNER1, D2, correlation_id=CORR)
    assert await world.service.list_obligations(OUTSIDER, D2, correlation_id=CORR) == []


async def test_evidence_needs_evidence_read_and_holds_no_names() -> None:
    from .attestation_world import AUDITOR

    world = await build_world()
    ids = await seed_obligations(world)
    await _attest(world, OWNER1, ids, "bot-1")
    with pytest.raises(ForbiddenError):
        await world.service.evidence(STEWARD, D1, "q1", correlation_id=CORR)
    # The auditor needs evidence.read in the domain; the world auditor holds it.
    body = await world.service.evidence(AUDITOR, D1, "q1", correlation_id=CORR)
    assert body["counts"]["attested"] == 1 and body["counts"]["pending"] == 3
    assert body["sha256"].startswith("sha256:")
    assert "title" not in body
