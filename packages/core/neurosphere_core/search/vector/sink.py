"""Index sink that embeds catalog documents within the budget and keeps the cosine index (PRP-135).

Only ``SearchDocument.text`` (text already indexed for lexical search) is embedded, as a
``CatalogText``. A document the budget could not cover stays searchable lexically; it is remembered
and retried at the end of the next refresh (the indexer will not resend an unchanged document).
Counts are logged, never text or ids.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence

from neurosphere_core.search.embedding import (
    CatalogText,
    EmbeddingService,
    RefreshAllowance,
)
from neurosphere_core.search.embedding.models import Vector
from neurosphere_core.search.fixture.index import SearchDocument
from neurosphere_core.search.vector.index import InProcessCosineIndex

__all__ = ["VectorIndexSink"]

_log = logging.getLogger("neurosphere_core.search.vector")


class VectorIndexSink:
    """``IndexSink`` (plus the refresh hooks) feeding an ``InProcessCosineIndex``."""

    def __init__(self, embedding: EmbeddingService, index: InProcessCosineIndex | None) -> None:
        self._embedding = embedding
        self._cosine_index = index
        self._allowance: RefreshAllowance | None = None
        self._pending: dict[str, SearchDocument] = {}

    @property
    def index(self) -> InProcessCosineIndex | None:
        return self._cosine_index

    @property
    def pending(self) -> int:
        return len(self._pending)

    def begin_refresh(self) -> None:
        self._allowance = self._embedding.budget.start_refresh()

    async def finish_refresh(self) -> None:
        """Retry documents an earlier refresh could not cover, then close the allowance."""
        if self._pending and self._allowance is not None and not self._allowance.exhausted:
            await self._embed(list(self._pending.values()))
        self._allowance = None

    async def upsert(self, documents: Sequence[SearchDocument]) -> None:
        await self._embed(list(documents))

    async def delete(self, ids: Sequence[str]) -> None:
        for doc_id in ids:
            self._pending.pop(doc_id, None)
        await self._drop(ids)

    async def _put(self, pairs: Sequence[tuple[SearchDocument, Vector]]) -> None:
        for document, vector in pairs:
            if self._cosine_index is not None:
                self._cosine_index.upsert(document, vector)

    async def _drop(self, ids: Sequence[str]) -> None:
        if self._cosine_index is not None:
            self._cosine_index.delete(ids)

    async def _embed(self, documents: list[SearchDocument]) -> None:
        allowance = self._allowance or self._embedding.budget.start_refresh()
        by_id = {d.id: d for d in documents}
        items = {i: CatalogText(d.text) for i, d in by_id.items() if d.text.strip()}
        blank = sorted(by_id.keys() - items.keys())  # nothing to embed: lexical only
        outcome = await self._embedding.embed_items(items, allowance)
        # A stale vector for changed text must not rank; those documents stay lexical-only.
        await self._drop([*blank, *sorted(outcome.skipped)])
        await self._put([(by_id[i], v) for i, v in sorted(outcome.vectors.items())])
        for doc_id in [*blank, *outcome.vectors]:
            self._pending.pop(doc_id, None)
        for doc_id in outcome.skipped:
            self._pending[doc_id] = by_id[doc_id]
        _log.info(
            "embedding refresh: %d embedded, %d cached, %d skipped",
            outcome.embedded,
            outcome.cache_hits,
            len(outcome.skipped),
        )
