"""Ending entitlements (PRP-118 AC4): a complete run ends what it no longer sees; a truncated,
failed or uncollected run changes nothing."""

from __future__ import annotations

import pytest
from neurosphere_workers.projections.identity import projection

from .identity_world import SCOPE, IdentityWorld, attrs

OTHER_ROLE = "ba92f5b4-2d11-453d-a403-e96b0029c9fe"  # Storage Blob Data Contributor


async def _two_roles_then(world: IdentityWorld) -> dict[str, str]:
    ids = await world.seed()
    world.tenant.arm_roles = [
        ("2a2b9908-6ea1-4ae2-8e65-a410df84e7d1", SCOPE),
        (OTHER_ROLE, SCOPE),
    ]
    await world.run()
    assert len(await world.entitlement_edges(ids["identity"])) == 2
    world.tenant.arm_roles = [("2a2b9908-6ea1-4ae2-8e65-a410df84e7d1", SCOPE)]
    world.clock.advance(7 * 3600)
    return ids


def _ended(edges: list[object]) -> dict[str, str | None]:
    out: dict[str, str | None] = {}
    for edge in edges:
        name = str(edge.entitlements[0].role_or_permission)  # type: ignore[attr-defined]
        end = edge.validity.valid_to  # type: ignore[attr-defined]
        out[name] = None if end is None else str(getattr(end, "root", end))
    return out


async def test_a_complete_run_ends_what_it_no_longer_sees() -> None:
    world = IdentityWorld()
    ids = await _two_roles_then(world)
    await world.run()
    ended = _ended(await world.entitlement_edges(ids["identity"]))
    assert ended["Storage Blob Data Reader"] is None
    assert ended["Storage Blob Data Contributor"] is not None
    assert attrs(await world.identity(ids["identity"]))["entitlement_edges"] == 1


async def test_a_failed_arm_read_ends_nothing() -> None:
    world = IdentityWorld()
    ids = await _two_roles_then(world)
    world.tenant.status = {"Microsoft.Authorization": 500}
    await world.run()
    ended = _ended(await world.entitlement_edges(ids["identity"]))
    assert set(ended.values()) == {None}
    state = attrs(await world.identity(ids["identity"]))
    assert state["entitlement_collection"] == "partial"
    assert state["entitlement_edges"] == 2  # kept in the ledger, not ended


async def test_a_throttled_run_changes_no_edge() -> None:
    world = IdentityWorld()
    ids = await _two_roles_then(world)
    world.tenant.status = {"appRoleAssignments": 429}
    await world.run()
    assert set(_ended(await world.entitlement_edges(ids["identity"])).values()) == {None}
    state = attrs(await world.identity(ids["identity"]))
    assert (state["entitlement_collection"], state["entitlement_reason"]) == (
        "not_collected",
        "rate_limited",
    )


async def test_a_reappearing_entitlement_is_open_again() -> None:
    world = IdentityWorld()
    ids = await _two_roles_then(world)
    await world.run()
    world.tenant.arm_roles.append((OTHER_ROLE, SCOPE))
    world.clock.advance(7 * 3600)
    await world.run()
    assert set(_ended(await world.entitlement_edges(ids["identity"])).values()) == {None}


async def test_a_truncated_catalog_read_ends_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    """A target type that fills the candidate cap may hold more: a grant that misses is not proof
    the entitlement went away, so its kind is incomplete and no edge of it is ended."""
    world = IdentityWorld()
    ids = await _two_roles_then(world)
    world.tenant.arm_roles = [("2a2b9908-6ea1-4ae2-8e65-a410df84e7d1", SCOPE), (OTHER_ROLE, SCOPE)]
    # A cap of 0 makes every target type "full": each grant misses, as one past the cut would.
    monkeypatch.setattr(projection, "CANDIDATES_PER_TYPE", 0)
    await world.run()
    ended = _ended(await world.entitlement_edges(ids["identity"]))
    assert set(ended.values()) == {None}
    state = attrs(await world.identity(ids["identity"]))
    assert state["entitlement_collection"] == "partial"
    assert state["entitlement_reason"] is not None  # an earlier reason (surface_not_enabled) wins
    assert state["unmatched_targets"] >= 2  # both ARM roles (plus any app role) miss
    assert state["entitlement_edges"] == 2
