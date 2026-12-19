"""PRP-118 AC4/AC7: missing admin consent degrades to "not collected" with a reason; it never
reads as "no access" and never ends an entitlement that was seen before."""

from __future__ import annotations

import pytest
from projections_identity.identity_world import (  # pyright: ignore[reportMissingImports]
    IdentityWorld,
    attrs,
)


@pytest.mark.parametrize("code", [401, 403])
async def test_lookup_without_consent_is_not_collected(code: int) -> None:
    world = IdentityWorld()
    ids = await world.seed()
    world.tenant.status = {"servicePrincipals": code}
    await world.run()
    state = attrs(await world.identity(ids["identity"]))
    assert state["entitlement_collection"] == "not_collected"
    assert state["entitlement_reason"] == "identity_consent_missing"
    assert await world.entitlement_edges(ids["identity"]) == []


async def test_consent_withdrawn_after_a_run_ends_nothing() -> None:
    world = IdentityWorld()
    ids = await world.seed()
    await world.run()
    before = await world.entitlement_edges(ids["identity"])
    assert before, "the first run observed no entitlement"
    world.tenant.status = {"Microsoft.Authorization": 403}
    world.clock.advance(7 * 3600)
    await world.run()
    after = await world.entitlement_edges(ids["identity"])
    assert [e.validity.valid_to for e in after] == [None] * len(before)
    state = attrs(await world.identity(ids["identity"]))
    assert state["entitlement_collection"] == "partial"
    assert state["entitlement_reason"] == "identity_consent_missing"
