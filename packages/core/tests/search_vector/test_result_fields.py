"""Additive transparency fields: optional, defaulted, and absent on a plain lexical search."""

from __future__ import annotations

from neurosphere_core.search import SearchHit, SearchRequest, SearchResult
from neurosphere_core.search.fixture import FixtureSearchIndex, documents_from_catalog

from .vec_helpers import World, agent, cid, domain_doc, make_scope, request


def test_existing_constructions_still_validate() -> None:
    hit = SearchHit(id=cid("agent", "a"), score=1.0)
    assert hit.lexical_score is None and hit.vector_score is None
    result = SearchResult(hits=[hit], matched=1, partial=False)
    assert result.ranking is None
    assert result.signals_used == []
    assert result.fallback_reason is None
    assert (
        SearchRequest.model_validate(
            {"term": "x", "budget": {"timeout_ms": 10, "limit": 1, "max_depth": 0}}
        ).mode
        is None
    )


async def test_plain_lexical_search_is_untouched() -> None:
    entities = [domain_doc("alpha"), agent("alpha", "a1", "triage agent")]
    index = FixtureSearchIndex(documents_from_catalog(entities))
    result = await index.search(make_scope([cid("domain", "alpha")]), request("triage"))
    assert result.ranking is None
    assert result.signals_used == []
    assert result.hits[0].lexical_score is None


async def test_hybrid_hits_carry_both_scores() -> None:
    entities = [
        domain_doc("alpha"),
        agent("alpha", "a1", "triage agent for support tickets"),
        agent("alpha", "a2", "billing reconciliation bot"),
    ]
    world = await World(entities).build()
    result = await world.hybrid().search(make_scope([cid("domain", "alpha")]), request("triage"))
    top = result.hits[0]
    assert top.id == cid("agent", "a1")
    assert top.lexical_score is not None and top.vector_score is not None
    assert result.ranking == "hybrid"
    assert result.fallback_reason is None
    vector_only = [h for h in result.hits if h.lexical_score is None]
    assert all(h.vector_score is not None for h in vector_only)
