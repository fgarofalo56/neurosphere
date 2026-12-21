"""Vector retrieval, fusion and the duplicates similarity adapter (PRP-135)."""

from neurosphere_core.search.vector.fusion import RRF_K, rrf_fuse
from neurosphere_core.search.vector.index import (
    DEFAULT_MAX_CANDIDATES,
    InProcessCosineIndex,
    normalize,
)
from neurosphere_core.search.vector.protocol import VectorLegResult, VectorQuery, VectorRetriever
from neurosphere_core.search.vector.scope import document_in_scope, scope_matcher
from neurosphere_core.search.vector.similarity import AgentVectorSimilarity
from neurosphere_core.search.vector.sink import VectorIndexSink

__all__ = [
    "DEFAULT_MAX_CANDIDATES",
    "RRF_K",
    "AgentVectorSimilarity",
    "InProcessCosineIndex",
    "VectorIndexSink",
    "VectorLegResult",
    "VectorQuery",
    "VectorRetriever",
    "document_in_scope",
    "normalize",
    "rrf_fuse",
    "scope_matcher",
]
