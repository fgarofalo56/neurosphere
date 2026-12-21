"""Campaign management: who may, ETags, state moves, 404 for foreign ids (PRP-130 criteria 1, 9)."""

from __future__ import annotations

import pytest
from neurosphere_core.errors import (
    ForbiddenError,
    InvalidSchemaError,
    NotFoundError,
    StaleVersionError,
)

from .attestation_world import (
    ADMIN,
    AUDITOR,
    D1,
    D2,
    OUTSIDER,
    STEWARD,
    VIEWER,
    build_world,
    campaign_input,
)

CORR = "corr-test"


async def test_a_steward_creates_activates_and_closes_with_etags() -> None:
    world = await build_world()
    made = await world.service.create_campaign(STEWARD, D1, campaign_input(), correlation_id=CORR)
    assert made.campaign.status == "draft"
    with pytest.raises(StaleVersionError):
        await world.service.activate_campaign(
            STEWARD, D1, "q1", if_match='"wrong"', correlation_id=CORR
        )
    active = await world.service.activate_campaign(
        STEWARD, D1, "q1", if_match=made.etag, correlation_id=CORR
    )
    assert active.campaign.status == "active" and active.campaign.activated_at
    with pytest.raises(StaleVersionError) as caught:
        await world.service.activate_campaign(
            STEWARD, D1, "q1", if_match=active.etag, correlation_id=CORR
        )
    assert caught.value.reason == "attestation_campaign_not_editable"
    closed = await world.service.close_campaign(
        STEWARD, D1, "q1", if_match=active.etag, correlation_id=CORR
    )
    assert closed.campaign.status == "closed"
    with pytest.raises(StaleVersionError):
        await world.service.close_campaign(
            STEWARD, D1, "q1", if_match=closed.etag, correlation_id=CORR
        )


async def test_the_creator_is_the_server_derived_person_and_ids_are_unique() -> None:
    world = await build_world()
    made = await world.service.create_campaign(STEWARD, D1, campaign_input(), correlation_id=CORR)
    assert made.campaign.created_by.endswith("p-" + "3" * 64)
    with pytest.raises(StaleVersionError) as caught:
        await world.service.create_campaign(STEWARD, D1, campaign_input(), correlation_id=CORR)
    assert caught.value.reason == "attestation_campaign_exists"


@pytest.mark.parametrize("scope", [VIEWER, AUDITOR, OUTSIDER])
async def test_only_attestation_managers_in_the_domain_manage_campaigns(scope) -> None:
    world = await build_world()
    with pytest.raises(ForbiddenError):
        await world.service.create_campaign(scope, D1, campaign_input(), correlation_id=CORR)
    assert await world.stores.campaigns.list("acme", D1) == []


async def test_admin_holds_it_per_domain_only() -> None:
    world = await build_world()
    await world.service.create_campaign(ADMIN, D1, campaign_input("by-admin"), correlation_id=CORR)
    with pytest.raises(ForbiddenError):
        await world.service.create_campaign(ADMIN, D2, campaign_input("x"), correlation_id=CORR)


async def test_a_campaign_id_in_another_domain_is_the_same_404_with_a_denial() -> None:
    world = await build_world()
    await world.service.create_campaign(STEWARD, D1, campaign_input(), correlation_id=CORR)
    with pytest.raises(NotFoundError) as foreign:
        await world.service.get_campaign(STEWARD, D2, "q1", correlation_id=CORR)
    with pytest.raises(NotFoundError) as missing:
        await world.service.get_campaign(STEWARD, D2, "nope", correlation_id=CORR)
    assert foreign.value.reason == missing.value.reason == "attestation_campaign_not_found"
    assert any(r.get("kind") == "denied" or "denied" in str(r) for r in world.audit_records())


async def test_a_past_first_due_date_cannot_activate() -> None:
    world = await build_world()
    made = await world.service.create_campaign(
        STEWARD, D1, campaign_input(first_due_at="2026-11-01T00:00:00Z"), correlation_id=CORR
    )
    with pytest.raises(InvalidSchemaError) as caught:
        await world.service.activate_campaign(
            STEWARD, D1, "q1", if_match=made.etag, correlation_id=CORR
        )
    assert caught.value.reason == "attestation_due_in_past"


async def test_invalid_input_is_a_schema_error_naming_no_value() -> None:
    world = await build_world()
    with pytest.raises(InvalidSchemaError) as caught:
        await world.service.create_campaign(
            STEWARD, D1, campaign_input(reminder_offsets_days=(1, 7)), correlation_id=CORR
        )
    assert "Quarterly" not in str(caught.value)


async def test_audit_carries_ids_and_codes_only() -> None:
    world = await build_world()
    await world.service.create_campaign(
        STEWARD, D1, campaign_input(title="Jane Roe review"), correlation_id=CORR
    )
    text = world.audit_text()
    assert "Jane" not in text and "Roe" not in text
