"""Caps are enforced before the call; exhaustion degrades and never raises into a search."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from neurosphere_core.search.embedding import (
    CatalogText,
    EmbeddingBudget,
    EmbeddingCache,
    EmbeddingService,
    FixtureEmbeddingProvider,
)


def _items(n: int, prefix: str = "t") -> dict[str, CatalogText]:
    return {f"id{i:04d}": CatalogText(f"{prefix} text number {i}") for i in range(n)}


async def test_per_refresh_cap_is_enforced_before_the_call() -> None:
    provider = FixtureEmbeddingProvider()
    service = EmbeddingService(provider, EmbeddingBudget(max_per_refresh=5, max_per_day=100))
    allowance = service.budget.start_refresh()
    out = await service.embed_items(_items(8), allowance)
    assert out.embedded == 5
    assert len(out.vectors) == 5
    assert set(out.skipped.values()) == {"embedding_budget_exhausted"}
    assert len(out.skipped) == 3
    assert allowance.exhausted
    assert service.budget.counter().used_today == 5


async def test_per_day_cap_spans_refreshes_and_rolls_over() -> None:
    now = [datetime(2026, 12, 21, 10, tzinfo=UTC)]
    budget = EmbeddingBudget(max_per_refresh=10, max_per_day=12, clock=lambda: now[0])
    service = EmbeddingService(FixtureEmbeddingProvider(), budget)
    first = await service.embed_items(_items(10, "a"), budget.start_refresh())
    second = await service.embed_items(_items(10, "b"), budget.start_refresh())
    assert first.embedded == 10
    assert second.embedded == 2
    assert budget.counter().used_today == 12
    now[0] += timedelta(days=1)
    third = await service.embed_items(_items(10, "c"), budget.start_refresh())
    assert third.embedded == 10


async def test_zero_cap_makes_no_provider_call() -> None:
    provider = FixtureEmbeddingProvider()
    service = EmbeddingService(provider, EmbeddingBudget(max_per_refresh=0, max_per_day=0))
    out = await service.embed_items(_items(3), service.budget.start_refresh())
    assert provider.calls == 0
    assert out.vectors == {}


async def test_query_counts_against_the_day_cap_only() -> None:
    import pytest
    from neurosphere_core.search.embedding import EmbeddingError

    service = EmbeddingService(
        FixtureEmbeddingProvider(), EmbeddingBudget(max_per_refresh=0, max_per_day=1)
    )
    await service.embed_query("first query")
    with pytest.raises(EmbeddingError) as info:
        await service.embed_query("second query")
    assert info.value.reason == "embedding_budget_exhausted"


async def test_provider_failure_refunds_and_skips() -> None:
    from neurosphere_core.search.embedding import EmbeddingError

    class Failing(FixtureEmbeddingProvider):
        async def embed(self, texts, purpose):  # type: ignore[no-untyped-def]
            raise EmbeddingError("embedding_timeout")

    service = EmbeddingService(Failing(), EmbeddingBudget(max_per_refresh=10, max_per_day=10))
    out = await service.embed_items(_items(4), service.budget.start_refresh())
    assert set(out.skipped.values()) == {"embedding_timeout"}
    assert service.budget.counter().used_today == 0


async def test_batches_respect_input_and_token_limits() -> None:
    seen: list[int] = []

    class Spy(FixtureEmbeddingProvider):
        async def embed(self, texts, purpose):  # type: ignore[no-untyped-def]
            seen.append(len(texts))
            return await super().embed(texts, purpose)

    service = EmbeddingService(
        Spy(), EmbeddingBudget(max_per_refresh=5000, max_per_day=5000), EmbeddingCache()
    )
    out = await service.embed_items(_items(2100), service.budget.start_refresh())
    assert out.embedded == 2100
    assert max(seen) <= 2048
    assert sum(seen) == 2100

    seen.clear()
    big = {f"k{i}": CatalogText("word " * 4000) for i in range(60)}  # ~20k bytes each
    out = await service.embed_items(big, service.budget.start_refresh())
    assert len(out.vectors) == 60
    assert len(seen) >= 2  # split on the 300,000-token aggregate estimate
