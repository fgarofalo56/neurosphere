"""AgentVectorSimilarity: structural SimilaritySignalProvider over stored vectors."""

from __future__ import annotations

from neurosphere_core.search.vector import AgentVectorSimilarity

from .vec_helpers import World, agent, cid, domain_doc


async def test_similarity_in_unit_range_and_none_without_a_vector() -> None:
    entities = [
        domain_doc("alpha"),
        agent("alpha", "a1", "invoice dispute resolver"),
        agent("alpha", "a2", "invoice dispute resolver"),
        agent("alpha", "a3", "kubernetes node autoscaler"),
    ]
    world = await World(entities).build()
    sim = AgentVectorSimilarity(world.index.vector_of)
    same = sim.similarity(cid("agent", "a1"), cid("agent", "a2"))
    other = sim.similarity(cid("agent", "a1"), cid("agent", "a3"))
    assert same is not None and other is not None
    assert same > 0.999
    assert 0.0 <= other < same
    assert sim.similarity(cid("agent", "a1"), cid("agent", "missing")) is None
    assert sim.similarity(cid("agent", "missing"), cid("agent", "a1")) is None


def test_matches_the_worker_protocol_shape() -> None:
    sim = AgentVectorSimilarity(lambda _id: None)
    assert callable(sim.similarity)
    assert sim.similarity("a", "b") is None
