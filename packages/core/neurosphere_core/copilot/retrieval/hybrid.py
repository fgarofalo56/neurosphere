"""Hybrid ranking over the published-docs corpus for ``search_docs`` (PRP-135 item 7).

The docs corpus is product-public (no domain permission), so there is no scope to trim: the
guarantees here are cost and content. Only docs passages are embedded (``DocsPassageText``), within
the shared embedding budget, lazily on the first hybrid search; a corpus larger than the
per-refresh cap is embedded up to the cap and the remainder ranks lexically, which the result
states (``passages_not_embedded``). Any failure of the vector leg (timeout, cap, mismatch,
provider error) returns the lexical ranking with a closed ``fallback_reason``.
"""

from __future__ import annotations

import asyncio
import math
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Final, Literal, Protocol, runtime_checkable

from neurosphere_core.copilot.retrieval.docs import DocsCorpus, DocsPassage
from neurosphere_core.search.embedding import (
    EMBEDDING_PROVIDER_ERROR,
    EMBEDDING_TIMEOUT,
    DocsPassageText,
    EmbeddingError,
    EmbeddingService,
    Vector,
)
from neurosphere_core.search.vector.fusion import rrf_fuse
from neurosphere_core.search.vector.index import normalize

__all__ = ["HybridDocsSearcher", "RankedDocsSearcher", "RankedPassages"]

_POOL: Final = 50
_RETRY_SECONDS: Final = 3600.0
_VECTOR_TIMEOUT_S: Final = 2.0
_SCORE_DECIMALS: Final = 9


@dataclass(frozen=True, slots=True)
class RankedPassages:
    passages: list[DocsPassage]
    ranking: Literal["lexical", "hybrid"]
    signals_used: list[str] = field(default_factory=list)
    fallback_reason: str | None = None
    passages_not_embedded: int = 0


@runtime_checkable
class RankedDocsSearcher(Protocol):
    """A docs searcher that can say how it ranked (``search_docs`` uses it when present)."""

    built_at: datetime

    def search(self, term: str, limit: int) -> list[DocsPassage]: ...

    async def search_ranked(self, term: str, limit: int) -> RankedPassages: ...


class HybridDocsSearcher:
    """``DocsSearcher`` plus ``search_ranked``: BM25 and passage vectors fused by RRF."""

    def __init__(
        self,
        corpus: DocsCorpus,
        embedding: EmbeddingService,
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._corpus = corpus
        self._embedding = embedding
        self._clock = clock
        self._vectors: dict[str, Vector] = {}
        self._by_id: dict[str, DocsPassage] = {}
        self._not_embedded = 0
        self._built = False
        self._next_retry = 0.0
        self._lock = asyncio.Lock()

    @property
    def built_at(self) -> datetime:
        return self._corpus.built_at

    @property
    def passages_not_embedded(self) -> int:
        return self._not_embedded

    def search(self, term: str, limit: int) -> list[DocsPassage]:
        return self._corpus.search(term, limit)

    def _all_passages(self) -> list[DocsPassage]:
        return list(self._corpus._passages)  # pyright: ignore[reportPrivateUsage]

    async def _ensure_vectors(self) -> None:
        async with self._lock:
            now = self._clock()
            if self._built and (self._not_embedded == 0 or now < self._next_retry):
                return
            passages = self._all_passages()
            self._by_id = {p.passage_id: p for p in passages}
            todo = {
                p.passage_id: DocsPassageText(f"{p.title} {p.heading} {p.text}")
                for p in passages
                if p.passage_id not in self._vectors
            }
            outcome = await self._embedding.embed_items(
                todo, self._embedding.budget.start_refresh()
            )
            for pid, vector in outcome.vectors.items():
                self._vectors[pid] = normalize(vector)
            self._not_embedded = len(self._by_id) - len(self._vectors)
            self._built = True
            self._next_retry = now + _RETRY_SECONDS

    async def search_ranked(self, term: str, limit: int) -> RankedPassages:
        capped = max(1, min(20, int(limit)))
        lexical = self._corpus.search(term, max(capped, _POOL))
        try:
            async with asyncio.timeout(_VECTOR_TIMEOUT_S):
                await self._ensure_vectors()
                query = normalize(await self._embedding.embed_query(term))
        except TimeoutError:
            return self._lexical(lexical, capped, EMBEDDING_TIMEOUT)
        except EmbeddingError as exc:
            return self._lexical(lexical, capped, exc.reason)
        except Exception:  # embeddings never fail a docs search
            return self._lexical(lexical, capped, EMBEDDING_PROVIDER_ERROR)
        if not self._vectors or len(query) != len(next(iter(self._vectors.values()))):
            return self._lexical(lexical, capped, "embedding_unavailable")
        scored = sorted(
            (
                (round(math.sumprod(query, vec), _SCORE_DECIMALS), pid)
                for pid, vec in self._vectors.items()
            ),
            key=lambda p: (-p[0], p[1]),
        )
        vector_ids = [pid for score, pid in scored[:_POOL] if score > 0.0]
        fused = rrf_fuse([[p.passage_id for p in lexical], vector_ids])
        known = {p.passage_id: p for p in lexical} | self._by_id
        passages = [replace(known[pid], score=score) for pid, score in fused[:capped]]
        return RankedPassages(
            passages=passages,
            ranking="hybrid",
            signals_used=["lexical", "embedding"],
            passages_not_embedded=self._not_embedded,
        )

    def _lexical(
        self, lexical: list[DocsPassage], limit: int, reason: str | None
    ) -> RankedPassages:
        return RankedPassages(
            passages=lexical[:limit],
            ranking="lexical",
            signals_used=["lexical"],
            fallback_reason=reason,
            passages_not_embedded=self._not_embedded,
        )
