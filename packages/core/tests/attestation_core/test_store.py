"""Stores: idempotent creation, sealing, the status machine (PRP-130 criteria 1 and 2)."""

from __future__ import annotations

import pytest
from neurosphere_contracts.risk.v1.attestation import Attestation
from neurosphere_core.catalog.attestation import (
    Obligation,
    ObligationMeta,
    in_memory_attestation_stores,
    plan_campaign,
)
from neurosphere_core.catalog.attestation.models import ATTESTATION_SEALED
from neurosphere_core.errors import StaleVersionError

from .attestation_basics import CUSTOMER, DOMAIN, agent, campaign, person, person_owner


def _first() -> Obligation:
    return plan_campaign(campaign(), [agent("a1", (person_owner("o", "1"),))], cycle=1)[0]


def _moved(item: Obligation, status: str, **changes: object) -> Obligation:
    body = {**item.attestation.model_dump(mode="json"), "status": status, **changes}
    return Obligation(attestation=Attestation.model_validate(body), meta=item.meta)


async def test_create_if_absent_is_idempotent() -> None:
    stores = in_memory_attestation_stores()
    item = _first()
    first, made = await stores.attestations.create_if_absent(item)
    again, made_again = await stores.attestations.create_if_absent(item)
    assert (made, made_again) == (True, False)
    assert again.etag == first.etag
    listed = await stores.attestations.list(CUSTOMER, DOMAIN)
    assert len(listed) == 1


async def test_a_second_create_only_write_is_refused() -> None:
    stores = in_memory_attestation_stores()
    await stores.attestations.create(_first())
    with pytest.raises(StaleVersionError):
        await stores.attestations.create(_first())


async def test_attested_and_waived_records_are_sealed_for_any_replace() -> None:
    stores = in_memory_attestation_stores()
    stored = await stores.attestations.create(_first())
    attested = _moved(
        stored.obligation,
        "attested",
        statement_code="still_owned",
        attested_by=person("1"),
        attested_at="2026-12-02T00:00:00Z",
    )
    sealed = await stores.attestations.replace(attested, if_match=stored.etag)
    for attempt in (attested, _moved(attested, "waived"), _moved(attested, "pending")):
        with pytest.raises(StaleVersionError) as caught:
            await stores.attestations.replace(attempt, if_match=sealed.etag)
        assert caught.value.reason == ATTESTATION_SEALED
    # A stale ETag against a sealed record is still reported as sealed.
    with pytest.raises(StaleVersionError) as caught:
        await stores.attestations.replace(attested, if_match=stored.etag)
    assert caught.value.reason == ATTESTATION_SEALED
    again = await stores.attestations.get(CUSTOMER, DOMAIN, attested.attestation_id)
    assert again is not None and again.etag == sealed.etag


async def test_status_machine_refuses_illegal_moves() -> None:
    stores = in_memory_attestation_stores()
    stored = await stores.attestations.create(_first())
    with pytest.raises(StaleVersionError) as caught:
        await stores.attestations.replace(_moved(stored.obligation, "waived"), if_match=stored.etag)
    assert caught.value.reason == "attestation_transition_refused"
    overdue = await stores.attestations.replace(
        _moved(stored.obligation, "overdue"), if_match=stored.etag
    )
    waived = await stores.attestations.replace(
        _moved(overdue.obligation, "waived"), if_match=overdue.etag
    )
    assert waived.obligation.status == "waived"


async def test_identity_fields_cannot_change() -> None:
    stores = in_memory_attestation_stores()
    stored = await stores.attestations.create(_first())
    forged = _moved(stored.obligation, "pending", due_at="2030-01-01T00:00:00Z")
    with pytest.raises(StaleVersionError):
        await stores.attestations.replace(forged, if_match=stored.etag)
    other_cycle = Obligation(
        attestation=stored.obligation.attestation,
        meta=ObligationMeta.model_validate({**stored.obligation.meta.model_dump(), "cycle": 2}),
    )
    with pytest.raises(StaleVersionError):
        await stores.attestations.replace(other_cycle, if_match=stored.etag)


async def test_a_lost_race_loses_on_the_etag() -> None:
    stores = in_memory_attestation_stores()
    stored = await stores.attestations.create(_first())
    await stores.attestations.replace(_moved(stored.obligation, "overdue"), if_match=stored.etag)
    with pytest.raises(StaleVersionError):
        await stores.attestations.replace(
            _moved(stored.obligation, "overdue"), if_match=stored.etag
        )


async def test_listing_pages_by_id_and_filters() -> None:
    stores = in_memory_attestation_stores()
    facts = [agent(f"a{i}", (person_owner("o", "1"),)) for i in range(5)]
    for item in plan_campaign(campaign(), facts, cycle=1):
        await stores.attestations.create(item)
    first = await stores.attestations.list(CUSTOMER, DOMAIN, limit=3)
    rest = await stores.attestations.list(
        CUSTOMER, DOMAIN, limit=3, after_id=first[-1].obligation.attestation_id
    )
    assert len(first) == 3 and len(rest) == 2
    mine = await stores.attestations.list(CUSTOMER, DOMAIN, person_id=person("1"))
    nobody = await stores.attestations.list(CUSTOMER, DOMAIN, person_id=person("9"))
    assert len(mine) == 5 and nobody == []
