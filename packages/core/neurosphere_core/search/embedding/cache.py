"""Content-hash embedding cache: an unchanged text is never embedded twice (PRP-135).

The key is a SHA-256 of the vector space and the text, so a model change misses. Only the digest
is kept as a key; the text is never stored.
"""

from __future__ import annotations

import hashlib
from collections import OrderedDict
from typing import Final

from neurosphere_core.search.embedding.models import EmbeddingSpace, Vector

__all__ = ["DEFAULT_CACHE_ENTRIES", "EmbeddingCache", "content_key"]

DEFAULT_CACHE_ENTRIES: Final = 50_000


def content_key(space: EmbeddingSpace, text: str) -> str:
    head = f"{space.model_id}|{space.dimensions}|{space.version}|"
    return hashlib.sha256(head.encode("utf-8") + text.encode("utf-8")).hexdigest()


class EmbeddingCache:
    """Bounded LRU of vectors by content hash."""

    def __init__(self, max_entries: int = DEFAULT_CACHE_ENTRIES) -> None:
        self._max = max(1, max_entries)
        self._items: OrderedDict[str, Vector] = OrderedDict()
        self.hits = 0
        self.misses = 0

    def __len__(self) -> int:
        return len(self._items)

    def get(self, space: EmbeddingSpace, text: str) -> Vector | None:
        key = content_key(space, text)
        vector = self._items.get(key)
        if vector is None:
            self.misses += 1
            return None
        self._items.move_to_end(key)
        self.hits += 1
        return vector

    def put(self, space: EmbeddingSpace, text: str, vector: Vector) -> None:
        key = content_key(space, text)
        self._items[key] = vector
        self._items.move_to_end(key)
        while len(self._items) > self._max:
            self._items.popitem(last=False)
