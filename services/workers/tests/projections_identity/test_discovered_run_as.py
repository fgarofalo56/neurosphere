"""Discovered run-as (PRP-118 AC6): the verification file found no documented field, so the
projection proposes no ``runs_as`` edge, and a declared edge is never touched."""

from __future__ import annotations

from neurosphere_core.catalog.protocol import EdgeFilter
from neurosphere_core.paging import PageRequest

from .identity_world import IdentityWorld


async def test_no_runs_as_edge_is_written_and_the_declared_one_is_unchanged() -> None:
    world = IdentityWorld()
    ids = await world.seed()
    scope = await world.scopes.get()
    before = await world.catalog.get_edge(scope, ids["runs_as"])
    await world.run()
    after = await world.catalog.get_edge(scope, ids["runs_as"])
    assert before is not None and after is not None
    assert after.model_dump() == before.model_dump()
    page = await world.catalog.list_edges_by_domain(
        scope, before.domain_id.root, EdgeFilter(relation_types=["runs_as"]), PageRequest()
    )
    assert [e.id for e in page.items] == [ids["runs_as"]]
