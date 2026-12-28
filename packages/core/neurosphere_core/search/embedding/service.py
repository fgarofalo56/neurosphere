"""Budgeted, cached, batched embedding on top of a provider (PRP-135).

Order of work for documents: type check, cache lookup, truncate to the per-input token limit,
reserve budget (BEFORE the call), batch within 2,048 inputs and 300,000 tokens per request, call.
An input that cannot be embedded is skipped with a closed reason; the caller keeps its lexical
rank. Nothing here logs or raises with text or vectors.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Final

from neurosphere_core.search.embedding.budget import EmbeddingBudget, RefreshAllowance
from neurosphere_core.search.embedding.cache import EmbeddingCache
from neurosphere_core.search.embedding.endpoint import (
    MAX_BATCH_INPUTS,
    MAX_BATCH_TOKENS,
    MAX_INPUT_TOKENS,
    estimate_tokens,
)
from neurosphere_core.search.embedding.inputs import (
    CatalogText,
    DocsPassageText,
    EmbeddingInput,
    TaskText,
    purpose_of,
)
from neurosphere_core.search.embedding.models import (
    EMBEDDING_BUDGET_EXHAUSTED,
    EmbeddingError,
    EmbeddingSpace,
    Purpose,
    Vector,
)
from neurosphere_core.search.embedding.providers import EmbeddingProvider

__all__ = ["EmbedOutcome", "EmbeddingService"]

_MAX_BYTES: Final = MAX_INPUT_TOKENS * 3


def _truncate(text: str) -> str:
    """Cut ``text`` so its token estimate stays within the per-input limit."""
    raw = text.encode("utf-8")
    if len(raw) <= _MAX_BYTES:
        return text
    return raw[:_MAX_BYTES].decode("utf-8", errors="ignore")


@dataclass(slots=True)
class EmbedOutcome:
    """Vectors by caller key, plus a closed reason for every key that has none."""

    vectors: dict[str, Vector] = field(default_factory=dict)
    skipped: dict[str, str] = field(default_factory=dict)
    cache_hits: int = 0
    embedded: int = 0


class EmbeddingService:
    """The one place texts reach a provider."""

    def __init__(
        self,
        provider: EmbeddingProvider,
        budget: EmbeddingBudget,
        cache: EmbeddingCache | None = None,
    ) -> None:
        self._provider = provider
        self.budget = budget
        self.cache = cache or EmbeddingCache()

    @property
    def provider(self) -> EmbeddingProvider:
        return self._provider

    @property
    def space(self) -> EmbeddingSpace:
        return self._provider.space

    @property
    def enabled(self) -> bool:
        return self._provider.enabled

    async def embed_items(
        self, items: Mapping[str, EmbeddingInput], allowance: RefreshAllowance
    ) -> EmbedOutcome:
        """Embed typed ``items`` (keyed by the caller's id) within ``allowance``."""
        out = EmbedOutcome()
        space = self.space
        pending: dict[Purpose, list[tuple[str, EmbeddingInput]]] = {}
        for key in sorted(items):
            item = items[key]
            purpose = purpose_of(item)  # refuses anything but the three typed inputs
            text = _truncate(item.text)
            cached = self.cache.get(space, text)
            if cached is not None:
                out.vectors[key] = cached
                out.cache_hits += 1
                continue
            pending.setdefault(purpose, []).append((key, _typed(purpose, text)))
        for purpose, entries in pending.items():
            await self._embed_group(purpose, entries, allowance, out)
        return out

    async def _embed_group(
        self,
        purpose: Purpose,
        entries: Sequence[tuple[str, EmbeddingInput]],
        allowance: RefreshAllowance,
        out: EmbedOutcome,
    ) -> None:
        granted = allowance.take(len(entries))  # reserved before any call
        for key, _ in entries[granted:]:
            out.skipped[key] = EMBEDDING_BUDGET_EXHAUSTED
        todo = list(entries[:granted])
        index = 0
        while index < len(todo):
            batch: list[tuple[str, EmbeddingInput]] = []
            tokens = 0
            while index < len(todo) and len(batch) < MAX_BATCH_INPUTS:
                size = estimate_tokens(todo[index][1].text)
                if batch and tokens + size > MAX_BATCH_TOKENS:
                    break
                batch.append(todo[index])
                tokens += size
                index += 1
            try:
                result = await self._provider.embed([i for _, i in batch], purpose)
            except EmbeddingError as exc:
                allowance.refund(len(todo) - index + len(batch))
                for key, _ in todo[index - len(batch) :]:
                    out.skipped[key] = exc.reason
                return
            for (key, item), vector in zip(batch, result.vectors, strict=True):
                self.cache.put(self.space, item.text, vector)
                out.vectors[key] = vector
                out.embedded += 1

    async def embed_query(self, text: str) -> Vector:
        """Embed one query (task text). Counts against the daily cap; raises ``EmbeddingError``."""
        space = self.space
        cached = self.cache.get(space, text)
        if cached is not None:
            return cached
        purpose_of(TaskText(text))
        if not self.budget.take_query():
            raise EmbeddingError(EMBEDDING_BUDGET_EXHAUSTED, "the daily embedding cap is reached")
        try:
            result = await self._provider.embed([TaskText(_truncate(text))], "task")
        except EmbeddingError:
            self.budget.refund_query()
            raise
        vector = result.vectors[0]
        self.cache.put(space, text, vector)
        return vector


def _typed(purpose: Purpose, text: str) -> EmbeddingInput:
    if purpose == "catalog":
        return CatalogText(text)
    if purpose == "docs":
        return DocsPassageText(text)
    return TaskText(text)
