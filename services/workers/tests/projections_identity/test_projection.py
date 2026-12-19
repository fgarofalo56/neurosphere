"""Projection end to end through the runner (PRP-118 AC3, AC4): edges, unmatched, state."""

from __future__ import annotations

from connector_runner_role.connector_runner_support import (  # pyright: ignore[reportMissingImports]
    DOMAIN,
    OTHER_DOMAIN,
)
from neurosphere_contracts.catalog.v1.entitled_to import EntitledToRelation

from .identity_world import SCOPE, IdentityWorld, attrs


async def test_a_run_writes_entitlement_edges_and_collection_state() -> None:
    world = IdentityWorld()
    ids = await world.seed()
    await world.run()
    edges = await world.entitlement_edges(ids["identity"])
    assert [e.target_id for e in edges] == [ids["inside"]]  # only the entity under the scope
    (edge,) = edges
    assert isinstance(edge, EntitledToRelation)
    (ent,) = edge.entitlements
    dumped = ent.model_dump(mode="json")
    for key in (
        "grant_kind",
        "role_or_permission",
        "scope_ref",
        "plane",
        "access",
        "source",
        "first_observed",
        "last_observed",
    ):
        assert dumped[key] is not None
    assert (dumped["role_or_permission"], dumped["plane"], dumped["access"]) == (
        "Storage Blob Data Reader",
        "data",
        "read",
    )
    assert dumped["scope_ref"] == SCOPE
    assert edge.provenance.method == "import"
    assert edge.status.root == "asserted"
    state = attrs(await world.identity(ids["identity"]))
    assert state["entitlement_collection"] == "partial"  # delegated grants and dir roles off
    assert state["entitlement_reason"] == "surface_not_enabled"
    assert state["entitlement_planes"] == "azure_rbac,directory"
    assert state["entitlement_collected_at"]
    # The app role's resource service principal is no catalog entity: counted, not created.
    assert state["unmatched_targets"] == 1


async def test_unmatched_targets_never_create_entities() -> None:
    world = IdentityWorld()
    ids = await world.seed()
    world.tenant.arm_roles = [("00000000-0000-4000-8000-00000000ffff", "/subscriptions/none")]
    before = len(world.catalog._backend._docs)  # type: ignore[attr-defined]
    await world.run()
    state = attrs(await world.identity(ids["identity"]))
    assert state["unmatched_targets"] == 2
    assert await world.entitlement_edges(ids["identity"]) == []
    after = len(world.catalog._backend._docs)  # type: ignore[attr-defined]
    assert after == before  # only the identity document changed (same id)


async def test_replay_is_idempotent() -> None:
    world = IdentityWorld()
    ids = await world.seed()
    await world.run()
    first = await world.entitlement_edges(ids["identity"])
    world.clock.advance(3600 * 7)
    await world.run()
    second = await world.entitlement_edges(ids["identity"])
    assert [e.id for e in first] == [e.id for e in second]
    assert second[0].first_observed == first[0].first_observed
    assert second[0].entitlements[0].first_observed == first[0].entitlements[0].first_observed


async def test_identities_outside_the_config_domains_are_not_targets() -> None:
    world = IdentityWorld()
    ids = await world.seed(domain=OTHER_DOMAIN)
    await world.run()
    assert world.tenant.requests == []
    assert "entitlement_collection" not in attrs(await world.identity(ids["identity"]))
    assert DOMAIN != OTHER_DOMAIN


async def test_unknown_role_is_admin_with_reason() -> None:
    world = IdentityWorld()
    ids = await world.seed()
    world.tenant.arm_roles = [("00000000-0000-4000-8000-00000000ffff", SCOPE)]
    await world.run()
    (edge,) = await world.entitlement_edges(ids["identity"])
    ent = edge.entitlements[0]
    assert ent.access == "admin"
    assert ent.access_reason is not None and ent.access_reason.root == "unmapped_role"
