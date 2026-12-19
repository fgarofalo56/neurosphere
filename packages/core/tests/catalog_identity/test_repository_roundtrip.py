"""The catalog unions carry WorkloadIdentity, RunsAs and EntitledTo (PRP-118 item 2)."""

from __future__ import annotations

from typing import get_args

from neurosphere_contracts.catalog.v1.entitled_to import EntitledToRelation
from neurosphere_contracts.catalog.v1.runs_as import RunsAsRelation
from neurosphere_contracts.catalog.v1.workload_identity import WorkloadIdentity
from neurosphere_core.catalog.protocol import CatalogEdge, CatalogEntity
from neurosphere_core.catalog.repo import InMemoryCatalogRepository
from neurosphere_core.catalog.repo.documents import EDGE_MODELS, ENTITY_MODELS

from .identity_support import D1, agent_version, edge, grounding, identity, make_scope


def test_unions_and_document_models_include_the_identity_types() -> None:
    assert WorkloadIdentity in get_args(CatalogEntity)
    assert {RunsAsRelation, EntitledToRelation} <= set(get_args(CatalogEdge))
    assert ENTITY_MODELS["workload_identity"] is WorkloadIdentity
    assert EDGE_MODELS["runs_as"] is RunsAsRelation
    assert EDGE_MODELS["entitled_to"] is EntitledToRelation


async def test_round_trip_in_memory() -> None:
    repo = InMemoryCatalogRepository()
    scope = make_scope([D1])
    av, ident, src = agent_version(), identity(), grounding()
    for entity in (av, ident, src):
        await repo.create_entity(scope, entity)
    stored = await repo.get_entity(scope, ident.id)
    assert isinstance(stored, WorkloadIdentity)
    assert stored.client_id is not None
    runs = await repo.put_edge(scope, edge("runs_as", av.id, ident.id), None)
    ent = await repo.put_edge(scope, edge("entitled_to", ident.id, src.id), None)
    assert isinstance(await repo.get_edge(scope, runs.id), RunsAsRelation)
    got = await repo.get_edge(scope, ent.id)
    assert isinstance(got, EntitledToRelation)
    assert len(got.entitlements) == 2
