"""In-process cosine index (PRP-135): the vector backend of the fixture and small deployments.

The scope filter runs BEFORE any scoring, and only in-scope vectors are touched, so an
out-of-scope near-duplicate can neither appear nor change an in-scope rank, count or score.
Vectors are L2-normalised on the way in; the score is a dot product (``math.sumprod``). In-scope
candidates are capped (deterministically, by canonical id) and the leg reports ``partial`` when
the cap or the clock cut it short. No numpy, no network.
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable, Iterable, Sequence
from typing import Final

from neurosphere_contracts.scope.v1.identity_scope import IdentityScope

from neurosphere_core.search.embedding.models import (
    EMBEDDING_MODEL_MISMATCH,
    EmbeddingError,
    EmbeddingSpace,
    Vector,
)
from neurosphere_core.search.fixture.index import SearchDocument
from neurosphere_core.search.protocol import SearchRequest
from neurosphere_core.search.vector.protocol import VectorLegResult, VectorQuery
from neurosphere_core.search.vector.scope import scope_matcher

__all__ = ["DEFAULT_MAX_CANDIDATES", "InProcessCosineIndex", "normalize"]

DEFAULT_MAX_CANDIDATES: Final = 20_000
_SCORE_DECIMALS: Final = 9
_CLOCK_EVERY: Final = 256


def normalize(vector: Sequence[float]) -> Vector:
    norm = math.sqrt(math.sumprod(vector, vector))
    if norm == 0.0:
        return tuple(0.0 for _ in vector)
    return tuple(v / norm for v in vector)


class InProcessCosineIndex:
    """Vectors of one embedding space, keyed by canonical id, scoped at query time."""

    def __init__(
        self,
        space: EmbeddingSpace,
        *,
        max_candidates: int = DEFAULT_MAX_CANDIDATES,
        min_score: float = 0.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._space = space
        self._max = max(1, max_candidates)
        self._min = min_score
        self._clock = clock
        self._docs: dict[str, SearchDocument] = {}
        self._vectors: dict[str, Vector] = {}

    @property
    def space(self) -> EmbeddingSpace:
        return self._space

    def __len__(self) -> int:
        return len(self._vectors)

    def vector_of(self, doc_id: str) -> Vector | None:
        """The stored (normalised) vector. Callers must already be inside the caller's scope."""
        return self._vectors.get(doc_id)

    def upsert(self, document: SearchDocument, vector: Sequence[float]) -> None:
        if len(vector) != self._space.dimensions:
            raise EmbeddingError(EMBEDDING_MODEL_MISMATCH, "vector dimension does not match")
        self._docs[document.id] = document
        self._vectors[document.id] = normalize(vector)

    def delete(self, ids: Iterable[str]) -> None:
        for doc_id in ids:
            self._docs.pop(doc_id, None)
            self._vectors.pop(doc_id, None)

    async def query(
        self, scope: IdentityScope, request: SearchRequest, query: VectorQuery, *, limit: int
    ) -> VectorLegResult:
        if query.space != self._space or len(query.values) != self._space.dimensions:
            raise EmbeddingError(EMBEDDING_MODEL_MISMATCH, "query vector is from another space")
        deadline = self._clock() + request.budget.timeout_ms / 1000.0
        # Scope BEFORE scoring: only in-scope documents are ever candidates.
        in_scope = scope_matcher(scope, request)
        candidates = [doc_id for doc_id in sorted(self._docs) if in_scope(self._docs[doc_id])]
        partial = len(candidates) > self._max
        candidates = candidates[: self._max]
        q = normalize(query.values)
        scored: list[tuple[float, str]] = []
        for n, doc_id in enumerate(candidates):
            if n % _CLOCK_EVERY == 0 and self._clock() > deadline:
                partial = True
                break
            score = round(math.sumprod(q, self._vectors[doc_id]), _SCORE_DECIMALS)
            if score > self._min:
                scored.append((score, doc_id))
        scored.sort(key=lambda p: (-p[0], p[1]))
        return VectorLegResult(
            hits=tuple((i, s) for s, i in scored[:limit]), matched=len(scored), partial=partial
        )
