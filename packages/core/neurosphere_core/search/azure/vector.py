"""Azure AI Search vector leg and vector index sink (PRP-135 item 4).

Shape (decided from the verified facts, see docs/runbooks/semantic-search.md): the lexical request
is unchanged and a SEPARATE vector-only request runs with the SAME authorization filter; the two
are fused in this process with the documented RRF. Azure's own fused ``@search.score`` is not used,
so per-hit lexical and vector scores stay available.

Authorization: the OData filter is built by ``build_filter`` from the server-derived scope only,
and the vector request uses ``vectorFilterMode`` ``preFilter`` (the filter is applied during the
nearest-neighbour traversal, so out-of-scope vectors are never candidates). ``postFilter`` and
``strictPostFilter`` are never used, nor is ``filterOverride``, which would replace the security
filter. Every returned document is re-checked against the scope. Documents embedded with another
model or version are filtered out by the same OData filter, and any that still arrive raise
``embedding_model_mismatch`` (spaces are never mixed).

Capability: the Azure vector leg is composed only when the matrix row ``ai_search.vector_search``
is supported for the deployment cloud and region. There is no verified Commercial row and the
Government row is ``unverified``, so today it is disabled (``embedding_capability_unavailable``)
and the in-process cosine index serves the vector leg.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from datetime import date
from typing import Any, Final

from azure.search.documents.models import VectorizedQuery
from neurosphere_contracts.scope.v1.identity_scope import IdentityScope

from neurosphere_core.capabilities import (
    CapabilityMatrix,
    CapabilityResult,
    DeploymentProfile,
    FeatureRequest,
    validate_profile,
)
from neurosphere_core.search.azure.client import SearchBackend, _aiter, _doc_in_scope
from neurosphere_core.search.azure.filters import (
    FIELD_ENTITY_ID,
    build_filter,
    build_search_text,
)
from neurosphere_core.search.azure.schema import (
    FIELD_EMBEDDING_MODEL,
    FIELD_EMBEDDING_VERSION,
    FIELD_VECTOR,
    encode_document_key,
)
from neurosphere_core.search.embedding import EmbeddingService
from neurosphere_core.search.embedding.models import (
    EMBEDDING_MODEL_MISMATCH,
    EmbeddingError,
    EmbeddingSpace,
    Vector,
)
from neurosphere_core.search.fixture.index import SearchDocument
from neurosphere_core.search.indexer import UploadBackend
from neurosphere_core.search.protocol import SearchRequest
from neurosphere_core.search.vector.protocol import VectorLegResult, VectorQuery
from neurosphere_core.search.vector.sink import VectorIndexSink

__all__ = ["AzureVectorIndexSink", "AzureVectorRetriever", "azure_vector_capability"]

UPLOAD_BATCH: Final = 500
_SCORE_DECIMALS: Final = 9
_SAFE_TOKEN: Final = re.compile(r"^[A-Za-z0-9._-]{1,64}\Z")
_SELECT: Final = [FIELD_ENTITY_ID, "domain_id", "customer_id", "cloud"]


def azure_vector_capability(
    cloud: str,
    region: str,
    *,
    matrix: CapabilityMatrix | None = None,
    today: date | None = None,
) -> CapabilityResult:
    """Resolve ``ai_search.vector_search`` for one cloud and region (same-cloud rows only)."""
    profile = DeploymentProfile.model_validate(
        {
            "cloud": cloud,
            "regions": (region,),
            "hosting": "aks",
            "analytics": "fabric",
            "features": (FeatureRequest(service="ai_search", feature="vector_search"),),
        }
    )
    result = validate_profile(profile, matrix, today)
    return next(r for r in result.results if r.kind == "feature")


def _space_clause(space: EmbeddingSpace) -> str:
    if not _SAFE_TOKEN.match(space.model_id) or not _SAFE_TOKEN.match(space.version):
        raise EmbeddingError(EMBEDDING_MODEL_MISMATCH, "embedding space cannot be filtered")
    return (
        f"{FIELD_EMBEDDING_MODEL} eq '{space.model_id}' and "
        f"{FIELD_EMBEDDING_VERSION} eq '{space.version}'"
    )


class AzureVectorRetriever:
    """``VectorRetriever`` over an Azure AI Search index with a vector field."""

    def __init__(self, backend: SearchBackend, *, space: EmbeddingSpace) -> None:
        self._backend = backend
        self._space = space

    async def query(
        self, scope: IdentityScope, request: SearchRequest, query: VectorQuery, *, limit: int
    ) -> VectorLegResult:
        if query.space != self._space or len(query.values) != self._space.dimensions:
            raise EmbeddingError(EMBEDDING_MODEL_MISMATCH, "query vector is from another space")
        scope_filter = build_filter(scope, request)
        if scope_filter is None or build_search_text(request.term) is None:
            return VectorLegResult(hits=(), matched=0)
        odata = f"({scope_filter}) and {_space_clause(self._space)}"
        allowed = {d.root for d in scope.allowed_domains}
        granted = {g.resource_id.root for g in scope.allowed_resources if "read" in g.permissions}
        pager = await self._backend.search(
            None,
            filter=odata,
            vector_queries=[
                VectorizedQuery(
                    vector=list(query.values), k_nearest_neighbors=limit, fields=FIELD_VECTOR
                )
            ],
            vector_filter_mode="preFilter",
            select=[*_SELECT, FIELD_EMBEDDING_MODEL, FIELD_EMBEDDING_VERSION],
            top=limit,
        )
        scored: list[tuple[float, str]] = []
        async for doc in _aiter(pager):
            if not _doc_in_scope(doc, scope, allowed, granted):
                continue  # defense in depth; the filter should have excluded it
            if (
                doc.get(FIELD_EMBEDDING_MODEL) != self._space.model_id
                or doc.get(FIELD_EMBEDDING_VERSION) != self._space.version
            ):
                raise EmbeddingError(EMBEDDING_MODEL_MISMATCH, "document is from another space")
            scored.append(
                (round(float(doc["@search.score"]), _SCORE_DECIMALS), doc[FIELD_ENTITY_ID])
            )
        scored.sort(key=lambda p: (-p[0], p[1]))
        return VectorLegResult(hits=tuple((i, s) for s, i in scored[:limit]), matched=len(scored))


class AzureVectorIndexSink(VectorIndexSink):
    """Writes vectors (and their model and version) into the index with partial merges.

    The lexical sink uploads the document itself; this one merges only the vector fields, within
    the same embedding budget and with the same retry of what a cap deferred. A document whose
    vector could not be refreshed has its vector fields cleared so a stale vector never ranks.
    """

    def __init__(
        self, embedding: EmbeddingService, backend: UploadBackend, *, space: EmbeddingSpace
    ) -> None:
        super().__init__(embedding, None)
        self._backend = backend
        self._space = space

    async def _put(self, pairs: Sequence[tuple[SearchDocument, Vector]]) -> None:
        rows = [
            {
                "id": encode_document_key(d.id),
                FIELD_VECTOR: [float(x) for x in v],
                FIELD_EMBEDDING_MODEL: self._space.model_id,
                FIELD_EMBEDDING_VERSION: self._space.version,
            }
            for d, v in pairs
        ]
        await self._merge(rows)

    async def _drop(self, ids: Sequence[str]) -> None:
        rows = [
            {
                "id": encode_document_key(i),
                FIELD_VECTOR: None,
                FIELD_EMBEDDING_MODEL: None,
                FIELD_EMBEDDING_VERSION: None,
            }
            for i in ids
        ]
        await self._merge(rows)

    async def _merge(self, rows: Sequence[Mapping[str, Any]]) -> None:
        for start in range(0, len(rows), UPLOAD_BATCH):
            batch = [dict(r) for r in rows[start : start + UPLOAD_BATCH]]
            await self._backend.merge_or_upload_documents(documents=batch)

    async def delete(self, ids: Sequence[str]) -> None:
        # The lexical sink deletes the document itself; a merge here would recreate a stub.
        for doc_id in ids:
            self._pending.pop(doc_id, None)
