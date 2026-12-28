"""The ``VectorRetriever`` port: a scoped nearest-neighbour leg (PRP-135).

An implementation must apply the scope (and the request's narrowing filters) BEFORE it scores or
ranks, exactly like ``AuthorizedSearch``: an out-of-scope vector is never a candidate, never
influences a rank or a score. It must refuse a query vector from another space with
``EmbeddingError(embedding_model_mismatch)`` instead of comparing across spaces.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from neurosphere_contracts.scope.v1.identity_scope import IdentityScope

from neurosphere_core.search.embedding.models import EmbeddingSpace, Vector
from neurosphere_core.search.protocol import SearchRequest

__all__ = ["VectorLegResult", "VectorQuery", "VectorRetriever"]


@dataclass(frozen=True, slots=True)
class VectorQuery:
    values: Vector
    space: EmbeddingSpace


@dataclass(frozen=True, slots=True)
class VectorLegResult:
    """Authorized neighbours, best first (cosine, ties by canonical id ascending)."""

    hits: tuple[tuple[str, float], ...]
    matched: int
    partial: bool = False


class VectorRetriever(Protocol):
    async def query(
        self, scope: IdentityScope, request: SearchRequest, query: VectorQuery, *, limit: int
    ) -> VectorLegResult: ...
