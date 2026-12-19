"""Subject identity view (PRP-118): scope hides, collection state is explicit, ends are shown."""

from __future__ import annotations

from datetime import UTC, datetime

from neurosphere_core.catalog.identity import identity_view
from neurosphere_core.catalog.repo import InMemoryCatalogRepository

from .identity_support import (
    CLIENT_B,
    D1,
    D2,
    agent_version,
    edge,
    grounding,
    identity,
    make_scope,
)

NOW = datetime(2026, 12, 18, 9, 0, tzinfo=UTC)


async def _world() -> tuple[InMemoryCatalogRepository, dict[str, str]]:
    repo = InMemoryCatalogRepository()
    full = make_scope([D1, D2])
    av = agent_version()
    collected = identity(
        attributes={
            "entitlement_collection": "partial",
            "entitlement_collected_at": "2026-12-18T08:00:00Z",
            "entitlement_planes": "azure_rbac,directory",
            "unmatched_targets": 3,
        }
    )
    never = identity(client_id=CLIENT_B)
    inside, outside = grounding("in", D1), grounding("out", D2)
    for entity in (av, collected, never, inside, outside):
        await repo.create_entity(full, entity)
    for target in (collected, never):
        await repo.put_edge(full, edge("runs_as", av.id, target.id), None)
    await repo.put_edge(full, edge("entitled_to", collected.id, inside.id), None)
    await repo.put_edge(full, edge("entitled_to", collected.id, outside.id), None)
    return repo, {"av": av.id, "collected": collected.id, "never": never.id}


async def test_view_lists_identities_entitlements_and_state() -> None:
    repo, ids = await _world()
    view = await identity_view(repo, make_scope([D1, D2]), ids["av"], now=NOW)
    assert view is not None
    by_id = {i.identity_id: i for i in view.identities}
    collected = by_id[ids["collected"]]
    assert collected.collection == "partial"
    assert collected.planes == ["azure_rbac", "directory"]
    assert collected.unmatched_targets == 3
    assert len(collected.entitlements) == 4  # two edges x two entitlements
    assert {e.access_reason for e in collected.entitlements} == {None, "unmapped_role"}
    never = by_id[ids["never"]]
    assert never.collection == "not_collected"  # never "no entitlements"
    assert never.entitlements == []


async def test_out_of_scope_targets_are_hidden_entirely() -> None:
    repo, ids = await _world()
    view = await identity_view(repo, make_scope([D1]), ids["av"], now=NOW)
    assert view is not None
    targets = {e.target_id for i in view.identities for e in i.entitlements}
    assert targets and all(":grounding_source:in" in t for t in targets)
    assert view.domain_ids == [D1]


async def test_missing_out_of_scope_or_wrong_type_is_none() -> None:
    repo, ids = await _world()
    assert await identity_view(repo, make_scope([D2]), ids["av"], now=NOW) is None
    assert await identity_view(repo, make_scope([D1]), ids["collected"], now=NOW) is None
    assert await identity_view(repo, make_scope([D1]), ids["av"] + "x", now=NOW) is None


async def test_an_ended_edge_shows_valid_to() -> None:
    repo = InMemoryCatalogRepository()
    scope = make_scope([D1])
    av, ident, src = agent_version(), identity(), grounding()
    for entity in (av, ident, src):
        await repo.create_entity(scope, entity)
    await repo.put_edge(scope, edge("runs_as", av.id, ident.id), None)
    ended = {"valid_from": "2026-12-01T08:00:00Z", "valid_to": "2026-12-10T08:00:00Z"}
    await repo.put_edge(scope, edge("entitled_to", ident.id, src.id, validity=ended), None)
    view = await identity_view(repo, scope, av.id, now=NOW)
    assert view is not None
    assert {e.valid_to for e in view.identities[0].entitlements} == {"2026-12-10T08:00:00Z"}
