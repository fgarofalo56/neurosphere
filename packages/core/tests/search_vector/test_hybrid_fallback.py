"""Every vector-leg failure degrades to the lexical result; searches never error."""

from __future__ import annotations

import asyncio
from typing import Any

from neurosphere_core.search.embedding import (
    EmbeddingBudget,
    EmbeddingError,
    EmbeddingService,
    FixtureEmbeddingProvider,
)
from neurosphere_core.search.hybrid import HybridAuthorizedSearch

from .vec_helpers import World, agent, cid, domain_doc, make_scope, request

SCOPE = make_scope([cid("domain", "alpha")])


def _entities() -> list[dict[str, object]]:
    items: list[dict[str, object]] = [domain_doc("alpha")]
    for i in range(5):
        items.append(agent("alpha", f"a{i}", f"payment dispute handler {i}"))
    return items


async def test_embedding_timeout_returns_lexical_partial() -> None:
    world = await World(_entities()).build()

    class Slow:
        async def query(self, *args: Any, **kwargs: Any) -> Any:
            await asyncio.sleep(5)

    search = HybridAuthorizedSearch(world.store, Slow(), world.embedding)  # type: ignore[arg-type]
    result = await search.search(SCOPE, request("payment dispute", timeout_ms=50))
    assert result.ranking == "lexical"
    assert result.fallback_reason == "embedding_timeout"
    assert result.partial is True
    assert result.partial_reason == "timeout_ms"
    assert result.signals_used == ["lexical"]
    lexical = await world.store.search(SCOPE, request("payment dispute"))
    assert [h.id for h in result.hits] == [h.id for h in lexical.hits]
    assert all(h.vector_score is None for h in result.hits)


async def test_budget_exhausted_degrades_without_error() -> None:
    world = await World(_entities(), max_per_day=0).build()
    result = await world.hybrid().search(SCOPE, request("payment dispute"))
    assert result.ranking == "lexical"
    assert result.fallback_reason == "embedding_budget_exhausted"
    assert result.hits


async def test_model_mismatch_disables_the_leg() -> None:
    world = await World(_entities()).build()

    class Other(FixtureEmbeddingProvider):
        @property
        def space(self):  # type: ignore[no-untyped-def]
            return type(super().space)("another-model", 64, "1")

    other = EmbeddingService(Other(), EmbeddingBudget())
    search = HybridAuthorizedSearch(world.store, world.index, other)
    result = await search.search(SCOPE, request("payment dispute"))
    assert result.ranking == "lexical"
    assert result.fallback_reason == "embedding_model_mismatch"


async def test_unexpected_vector_error_degrades() -> None:
    world = await World(_entities()).build()

    class Boom:
        async def query(self, *args: Any, **kwargs: Any) -> Any:
            raise RuntimeError("secret detail")

    search = HybridAuthorizedSearch(world.store, Boom(), world.embedding)  # type: ignore[arg-type]
    result = await search.search(SCOPE, request("payment dispute"))
    assert result.fallback_reason == "embedding_provider_error"
    assert "secret" not in result.model_dump_json()


async def test_lexical_error_still_propagates() -> None:
    world = await World(_entities()).build()

    class BadLexical:
        async def search(self, scope: Any, req: Any) -> Any:
            raise RuntimeError("lexical down")

    search = HybridAuthorizedSearch(BadLexical(), world.index, world.embedding)  # type: ignore[arg-type]
    try:
        await search.search(SCOPE, request("payment dispute"))
    except RuntimeError as exc:
        assert str(exc) == "lexical down"
    else:  # pragma: no cover
        raise AssertionError("expected the lexical error")


async def test_request_can_force_lexical() -> None:
    world = await World(_entities()).build()
    result = await world.hybrid().search(SCOPE, request("payment dispute", mode="lexical"))
    assert result.ranking == "lexical"
    assert result.fallback_reason is None
    assert result.signals_used == ["lexical"]


async def test_fixture_embedding_error_type_is_closed() -> None:
    assert issubclass(EmbeddingError, Exception)


async def test_hybrid_is_deterministic() -> None:
    world = await World(_entities()).build()
    first = await world.hybrid().search(SCOPE, request("payment dispute"))
    second = await world.hybrid().search(SCOPE, request("payment dispute"))
    assert first.model_dump() == second.model_dump()
    assert first.signals_used == ["lexical", "embedding"]
