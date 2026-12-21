"""PRP-135 item 7: hybrid ranking in ``search_docs``; the plain corpus path is unchanged."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from neurosphere_contracts.scope.v1.identity_scope import IdentityScope as ContractScope
from neurosphere_core.copilot.retrieval import DocsCorpus
from neurosphere_core.copilot.retrieval.hybrid import HybridDocsSearcher
from neurosphere_core.copilot.tools import ToolRegistry, search_docs_spec
from neurosphere_core.scope import IdentityScope
from neurosphere_core.search.embedding import (
    EmbeddingBudget,
    EmbeddingService,
    FixtureEmbeddingProvider,
)

FIXTURE = Path(__file__).parent / "fixtures" / "docs_site"
BASE = "https://docs.example.invalid/neurosphere/"
BUILT = datetime(2026, 12, 3, 9, 0, tzinfo=UTC)
NOW = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)


def _no_data_read() -> IdentityScope:
    """A caller with no data.read anywhere: product docs only."""
    contract = ContractScope.model_validate(
        {
            "schema_version": "1.0.0",
            "cloud": "commercial",
            "customer_id": "acme",
            "principal": {
                "principal_id": "commercial:acme:idp:person:p1",
                "principal_pseudonym": "p-0001",
                "principal_kind": "user",
            },
            "roles": [],
            "allowed_domains": [],
            "allowed_resources": [],
            "policy_version": "v1",
            "derived_at": "2026-01-01T00:00:00Z",
            "scope_hash": "sha256:" + hashlib.sha256(b"hybrid-docs").hexdigest(),
        }
    )
    return IdentityScope._from_verified_contract(contract)  # pyright: ignore[reportPrivateUsage]


def _corpus() -> DocsCorpus:
    return DocsCorpus.load(FIXTURE, BASE, clock=lambda: BUILT)


def _registry(docs: Any) -> ToolRegistry:
    return ToolRegistry(
        [search_docs_spec(docs=docs, catalog=None, summaries=None, clock=lambda: NOW)]
    )


def _hybrid(max_refresh: int = 2000, max_day: int = 20000) -> HybridDocsSearcher:
    service = EmbeddingService(
        FixtureEmbeddingProvider(),
        EmbeddingBudget(max_per_refresh=max_refresh, max_per_day=max_day),
    )
    return HybridDocsSearcher(_corpus(), service)


async def _invoke(docs: Any, term: str = "register a producer") -> Any:
    return await _registry(docs).invoke(
        "search_docs", {"term": term, "sources": ["product_docs"]}, _no_data_read()
    )


async def test_plain_corpus_result_is_unchanged() -> None:
    result = await _invoke(_corpus())
    first = result.records[0]
    assert set(first.data) == {"title", "heading", "url", "text", "corpus_built_at"}
    assert set(result.records[-1].data) == {"sources_included", "sections_omitted"}


async def test_hybrid_rows_carry_ranking_and_signals() -> None:
    result = await _invoke(_hybrid())
    first = result.records[0]
    assert first.data["ranking"] == "hybrid"
    assert first.data["signals_used"] == ["lexical", "embedding"]
    meta = result.records[-1].data["docs_ranking"]
    assert meta["ranking"] == "hybrid"  # type: ignore[index]
    assert meta["passages_not_embedded"] == 0  # type: ignore[index]
    assert meta["fallback_reason"] is None  # type: ignore[index]
    assert len(result.citations) == len(result.records) - 1


async def test_corpus_over_the_cap_embeds_to_the_cap_and_says_so() -> None:
    searcher = _hybrid(max_refresh=2)
    ranked = await searcher.search_ranked("register a producer", 5)
    assert ranked.ranking == "hybrid"
    assert ranked.passages_not_embedded == _corpus().passage_count - 2
    result = await _invoke(_hybrid(max_refresh=2))
    meta = result.records[-1].data["docs_ranking"]
    assert meta["passages_not_embedded"] > 0  # type: ignore[index]


async def test_exhausted_budget_falls_back_to_lexical_and_never_errors() -> None:
    searcher = _hybrid(max_refresh=0, max_day=0)
    ranked = await searcher.search_ranked("register a producer", 5)
    assert ranked.ranking == "lexical"
    assert ranked.fallback_reason == "embedding_budget_exhausted"
    lexical = _corpus().search("register a producer", 5)
    assert [p.passage_id for p in ranked.passages] == [p.passage_id for p in lexical]


async def test_only_docs_passages_reach_the_provider() -> None:
    seen: list[str] = []

    class Spy(FixtureEmbeddingProvider):
        async def embed(self, texts, purpose):  # type: ignore[no-untyped-def]
            seen.append(purpose)
            return await super().embed(texts, purpose)

    service = EmbeddingService(Spy(), EmbeddingBudget())
    searcher = HybridDocsSearcher(_corpus(), service)
    await searcher.search_ranked("register a producer", 3)
    assert set(seen) == {"docs", "task"}


async def test_second_search_does_not_reembed_the_corpus() -> None:
    provider = FixtureEmbeddingProvider()
    service = EmbeddingService(provider, EmbeddingBudget())
    searcher = HybridDocsSearcher(_corpus(), service)
    await searcher.search_ranked("register a producer", 3)
    calls = provider.calls
    await searcher.search_ranked("quarantine a blob", 3)
    assert provider.calls == calls + 1  # only the new query was embedded
