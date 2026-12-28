"""``HybridAuthorizedSearch``: lexical plus vector legs fused by reciprocal rank fusion (PRP-135).

Composed only when an operator turned hybrid on and the embedding provider is healthy; otherwise
the plain lexical search stays in place and nothing here runs.

Authorization: each leg applies the scope BEFORE it ranks (the lexical implementation and the
``VectorRetriever`` both do), so fusion only ever sees ids the caller may read. Out-of-scope
documents therefore cannot appear, change a fused rank, a count, a score, the ``partial`` flag or
a fallback reason. The two legs run concurrently under the request's own timeout.

Fallback: the vector leg failing for any reason (timeout, spend cap, model mismatch, provider
error) returns the lexical result with ``ranking="lexical"`` and a closed ``fallback_reason``; a
search never errors because of embeddings. A vector-leg timeout also marks the result partial.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Final, Literal

from neurosphere_contracts.scope.v1.identity_scope import IdentityScope

from neurosphere_core.search.embedding import (
    EMBEDDING_DISABLED,
    EMBEDDING_PROVIDER_ERROR,
    EMBEDDING_TIMEOUT,
    EmbeddingError,
    EmbeddingService,
)
from neurosphere_core.search.protocol import (
    AuthorizedSearch,
    SearchHit,
    SearchRequest,
    SearchResult,
)
from neurosphere_core.search.vector.fusion import rrf_fuse
from neurosphere_core.search.vector.protocol import VectorLegResult, VectorQuery, VectorRetriever

__all__ = ["HybridAuthorizedSearch"]

_POOL_FLOOR: Final = 50
_POOL_CEILING: Final = 1000
_SCORE_DECIMALS: Final = 9


@dataclass(frozen=True, slots=True)
class _VectorOutcome:
    result: VectorLegResult | None
    reason: str | None


class HybridAuthorizedSearch:
    """``AuthorizedSearch`` that fuses a lexical leg and a vector leg."""

    def __init__(
        self,
        lexical: AuthorizedSearch,
        vector: VectorRetriever,
        embedding: EmbeddingService,
        *,
        default_mode: Literal["lexical", "hybrid"] = "hybrid",
    ) -> None:
        self._lexical = lexical
        self._vector = vector
        self._embedding = embedding
        self._default_mode = default_mode

    async def search(self, scope: IdentityScope, request: SearchRequest) -> SearchResult:
        mode = request.mode or self._default_mode
        limit = request.budget.limit
        if mode == "lexical":
            return _as_lexical(await self._lexical.search(scope, request), limit, None)
        if not self._embedding.enabled:
            return _as_lexical(
                await self._lexical.search(scope, request), limit, EMBEDDING_DISABLED
            )

        pool = min(_POOL_CEILING, max(limit * 3, _POOL_FLOOR))
        leg_request = request.model_copy(
            update={"budget": request.budget.model_copy(update={"limit": pool}), "mode": None}
        )
        vector_task = asyncio.ensure_future(self._vector_leg(scope, leg_request))
        try:
            lexical = await self._lexical.search(scope, leg_request)
        except BaseException:
            vector_task.cancel()
            raise
        outcome = await vector_task
        if outcome.result is None:
            fell = _as_lexical(lexical, limit, outcome.reason)
            if outcome.reason == EMBEDDING_TIMEOUT:
                return fell.model_copy(update={"partial": True, "partial_reason": "timeout_ms"})
            return fell
        return _fuse(lexical, outcome.result, limit)

    async def _vector_leg(self, scope: IdentityScope, request: SearchRequest) -> _VectorOutcome:
        try:
            async with asyncio.timeout(request.budget.timeout_ms / 1000.0):
                values = await self._embedding.embed_query(request.term)
                query = VectorQuery(values=values, space=self._embedding.space)
                result = await self._vector.query(scope, request, query, limit=request.budget.limit)
        except TimeoutError:
            return _VectorOutcome(None, EMBEDDING_TIMEOUT)
        except EmbeddingError as exc:
            return _VectorOutcome(None, exc.reason)
        except Exception:  # a vector failure must never fail the search
            return _VectorOutcome(None, EMBEDDING_PROVIDER_ERROR)
        return _VectorOutcome(result, None)


def _as_lexical(result: SearchResult, limit: int, reason: str | None) -> SearchResult:
    """The lexical result in hybrid dress: same order, ``ranking="lexical"``, optional reason."""
    hits = [SearchHit(id=h.id, score=h.score, lexical_score=h.score) for h in result.hits[:limit]]
    partial, partial_reason = result.partial, result.partial_reason
    if not partial and result.matched > limit:
        partial, partial_reason = True, "limit"
    return SearchResult(
        hits=hits,
        matched=result.matched,
        partial=partial,
        partial_reason=partial_reason,
        ranking="lexical",
        signals_used=["lexical"],
        fallback_reason=reason,
    )


def _fuse(lexical: SearchResult, vector: VectorLegResult, limit: int) -> SearchResult:
    lex_scores = {h.id: h.score for h in lexical.hits}
    vec_scores = dict(vector.hits)
    fused = rrf_fuse([[h.id for h in lexical.hits], [i for i, _ in vector.hits]])
    hits = [
        SearchHit(
            id=i,
            score=s,
            lexical_score=lex_scores.get(i),
            vector_score=vec_scores.get(i),
        )
        for i, s in fused[:limit]
    ]
    matched = lexical.matched + len(vec_scores.keys() - lex_scores.keys())
    reason: Literal["limit", "timeout_ms"] | None = None
    if lexical.partial_reason == "timeout_ms":
        reason = "timeout_ms"
    elif len(fused) > limit or matched > limit or vector.partial:
        reason = "limit"
    return SearchResult(
        hits=hits,
        matched=max(matched, len(hits)),
        partial=reason is not None,
        partial_reason=reason,
        ranking="hybrid",
        signals_used=["lexical", "embedding"],
    )
