"""Unchanged text is never embedded twice; a model change misses."""

from __future__ import annotations

from neurosphere_core.search.embedding import (
    CatalogText,
    EmbeddingBudget,
    EmbeddingCache,
    EmbeddingService,
    EmbeddingSpace,
    FixtureEmbeddingProvider,
    content_key,
)


async def test_second_refresh_is_all_cache_hits_and_free() -> None:
    provider = FixtureEmbeddingProvider()
    service = EmbeddingService(provider, EmbeddingBudget(max_per_refresh=10, max_per_day=10))
    items = {"a": CatalogText("alpha agent"), "b": CatalogText("beta agent")}
    first = await service.embed_items(items, service.budget.start_refresh())
    second = await service.embed_items(items, service.budget.start_refresh())
    assert first.embedded == 2
    assert second.embedded == 0
    assert second.cache_hits == 2
    assert provider.calls == 1
    assert service.budget.counter().used_today == 2


def test_key_depends_on_space_and_never_contains_text() -> None:
    a = EmbeddingSpace("m1", 4, "1")
    b = EmbeddingSpace("m2", 4, "1")
    assert content_key(a, "hello") != content_key(b, "hello")
    assert "hello" not in content_key(a, "hello")


def test_lru_is_bounded() -> None:
    cache = EmbeddingCache(max_entries=2)
    space = EmbeddingSpace("m", 1, "1")
    for i in range(5):
        cache.put(space, f"t{i}", (float(i),))
    assert len(cache) == 2
    assert cache.get(space, "t0") is None
    assert cache.get(space, "t4") == (4.0,)
