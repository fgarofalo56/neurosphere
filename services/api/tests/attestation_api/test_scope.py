"""PRP-130 item 5: lists are scope-filtered; mine is the caller's own (AC9)."""

from __future__ import annotations

import pytest
from authz.authz_helpers import FINANCE, OPERATIONS  # pyright: ignore[reportMissingImports]

from .attestation_api_support import (
    BASE,
    OTHER_OWNER,
    OUTSIDER,
    OWNER,
    STEWARD,
    VIEWER,
    AttestationWorld,
    build,
)

OBLIGATIONS = f"{BASE}/domains/{FINANCE}/obligations"


@pytest.fixture
def world() -> AttestationWorld:
    return build()


def test_a_reader_lists_their_domain_only(world: AttestationWorld) -> None:
    world.make_active_campaign()
    ids = world.seed_obligations()
    listed = world.get(VIEWER, OBLIGATIONS)
    assert listed.status_code == 200
    assert {i["attestation_id"] for i in listed.json()["items"]} == set(ids.values())
    assert world.get(OUTSIDER, OBLIGATIONS).status_code == 403
    assert world.get(OUTSIDER, f"{BASE}/domains/{OPERATIONS}/obligations").json()["items"] == []


def test_mine_lists_the_callers_obligations_and_marks_them(world: AttestationWorld) -> None:
    world.make_active_campaign()
    ids = world.seed_obligations()
    mine = world.get(OWNER, OBLIGATIONS, mine="true").json()["items"]
    assert {i["attestation_id"] for i in mine} == {ids["bot-1"], ids["bot-2"]}
    assert all(i["is_mine"] for i in mine)
    other = world.get(OTHER_OWNER, OBLIGATIONS, mine="true").json()["items"]
    assert {i["attestation_id"] for i in other} == {ids["bot-2"]}
    steward = world.get(STEWARD, OBLIGATIONS, mine="true").json()["items"]
    assert ids["bot-3"] in {i["attestation_id"] for i in steward}
    assert world.get(VIEWER, OBLIGATIONS, mine="true").json()["items"] == []


def test_status_and_campaign_filters_narrow(world: AttestationWorld) -> None:
    world.make_active_campaign()
    world.seed_obligations()
    assert world.get(VIEWER, OBLIGATIONS, status="attested").json()["items"] == []
    assert len(world.get(VIEWER, OBLIGATIONS, campaign_id="q1").json()["items"]) == 3
    assert world.get(VIEWER, OBLIGATIONS, campaign_id="none").json()["items"] == []


def test_a_foreign_obligation_id_is_404_like_a_missing_one(world: AttestationWorld) -> None:
    world.make_active_campaign()
    ids = world.seed_obligations()
    foreign = world.get(OUTSIDER, f"{BASE}/domains/{OPERATIONS}/obligations/{ids['bot-1']}")
    missing = world.get(VIEWER, f"{OBLIGATIONS}/att-{'0' * 32}")
    assert foreign.status_code == missing.status_code == 404
    assert foreign.json()["reason"] == missing.json()["reason"] == "attestation_not_found"
    assert world.get(VIEWER, f"{OBLIGATIONS}/not-an-id").status_code == 422


def test_the_view_hides_owner_lists(world: AttestationWorld) -> None:
    world.make_active_campaign()
    world.seed_obligations()
    item = world.get(VIEWER, OBLIGATIONS).json()["items"][0]
    assert "owner_person_ids" not in item and item["is_mine"] is False
