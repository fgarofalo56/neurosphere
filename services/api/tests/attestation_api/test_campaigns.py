"""PRP-130 item 5: campaign routes, ETags, roles and scope (AC1, AC9)."""

from __future__ import annotations

import pytest
from authz.authz_helpers import FINANCE, OPERATIONS  # pyright: ignore[reportMissingImports]

from .attestation_api_support import (
    ADMIN,
    BASE,
    EXPIRED,
    NOBODY,
    OUTSIDER,
    STEWARD,
    VIEWER,
    AttestationWorld,
    build,
)

CAMPAIGNS = f"{BASE}/domains/{FINANCE}/campaigns"


@pytest.fixture
def world() -> AttestationWorld:
    return build()


def test_a_steward_creates_activates_and_closes_with_etags(world: AttestationWorld) -> None:
    created = world.post(STEWARD, CAMPAIGNS, world.campaign_body())
    assert created.status_code == 201, created.text
    assert created.json()["status"] == "draft"
    etag = created.headers["ETag"]
    missing = world.post(STEWARD, f"{CAMPAIGNS}/q1/activate")
    assert missing.status_code == 422
    assert missing.json()["reason"] == "precondition_required"
    stale = world.post(STEWARD, f"{CAMPAIGNS}/q1/activate", etag='"stale"')
    assert stale.status_code == 409
    active = world.post(STEWARD, f"{CAMPAIGNS}/q1/activate", etag=etag)
    assert active.status_code == 200 and active.json()["status"] == "active"
    again = world.post(STEWARD, f"{CAMPAIGNS}/q1/activate", etag=active.headers["ETag"])
    assert again.status_code == 409
    closed = world.post(STEWARD, f"{CAMPAIGNS}/q1/close", etag=active.headers["ETag"])
    assert closed.status_code == 200 and closed.json()["status"] == "closed"
    listed = world.get(VIEWER, CAMPAIGNS)
    assert listed.status_code == 200
    assert [c["campaign_id"] for c in listed.json()["items"]] == ["q1"]


def test_the_creator_is_never_taken_from_the_body(world: AttestationWorld) -> None:
    body = world.campaign_body(created_by="commercial:contoso:entra:person:p-" + "a" * 64)
    refused = world.post(STEWARD, CAMPAIGNS, body)
    assert refused.status_code == 422


@pytest.mark.parametrize("who", [VIEWER, OUTSIDER, EXPIRED, NOBODY])
def test_only_attestation_managers_create_campaigns(world: AttestationWorld, who: str) -> None:
    world.h.clock.now += 5  # the EXPIRED steward's assignment has lapsed
    response = world.post(who, CAMPAIGNS, world.campaign_body())
    assert response.status_code == 403
    assert world.get(STEWARD, CAMPAIGNS).json()["items"] == []


def test_admin_manages_campaigns_only_in_their_own_domain(world: AttestationWorld) -> None:
    ok = world.post(ADMIN, CAMPAIGNS, world.campaign_body(campaign_id="by-admin"))
    assert ok.status_code == 201
    other = world.post(
        ADMIN, f"{BASE}/domains/{OPERATIONS}/campaigns", world.campaign_body(campaign_id="x")
    )
    assert other.status_code == 403
    assert any(a.reason == "target_out_of_scope" for a in world.denials.attempts)


def test_a_campaign_in_another_domain_is_the_same_404_as_a_missing_one(
    world: AttestationWorld,
) -> None:
    world.make_active_campaign()
    other_steward = world.get(OUTSIDER, f"{BASE}/domains/{OPERATIONS}/campaigns/q1")
    missing = world.get(STEWARD, f"{CAMPAIGNS}/nope")
    assert other_steward.status_code == missing.status_code == 404
    assert other_steward.json()["reason"] == missing.json()["reason"]


def test_listing_never_crosses_domains(world: AttestationWorld) -> None:
    world.make_active_campaign()
    assert world.get(OUTSIDER, f"{BASE}/domains/{FINANCE}/campaigns").status_code == 403
    assert world.get(OUTSIDER, f"{BASE}/domains/{OPERATIONS}/campaigns").json()["items"] == []


def test_not_configured_lists_say_so_and_actions_are_503(world: AttestationWorld) -> None:
    from neurosphere_api.catalog.attestation import configure_attestation

    configure_attestation(world.h.app, None, "setting_off")
    listed = world.get(VIEWER, CAMPAIGNS)
    assert listed.status_code == 200
    assert listed.json()["available"] is False
    assert listed.json()["unavailable_reason"] == "setting_off"
    assert world.post(STEWARD, CAMPAIGNS, world.campaign_body()).status_code == 503


def test_mutations_are_audited_without_the_title(world: AttestationWorld) -> None:
    world.make_active_campaign()
    text = repr(world.records())
    assert "attestation.campaign_create" in text and "attestation.campaign_activate" in text
    assert "Quarterly" not in text
