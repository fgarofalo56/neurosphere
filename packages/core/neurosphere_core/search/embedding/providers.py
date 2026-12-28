"""The embedding port and its offline providers (PRP-135).

``Disabled`` is the default. ``Fixture`` is deterministic, hash-based, needs no network and exists
for tests and local use only: it is plumbing evidence, never a quality claim.
"""

from __future__ import annotations

import hashlib
import math
import re
from collections.abc import Sequence
from typing import Final, Protocol, runtime_checkable

from neurosphere_core.search.embedding.inputs import EmbeddingInput, require_inputs
from neurosphere_core.search.embedding.models import (
    EMBEDDING_DISABLED,
    EmbeddingBatch,
    EmbeddingError,
    EmbeddingSpace,
    Purpose,
    Vector,
)

__all__ = [
    "FIXTURE_DIMENSIONS",
    "FIXTURE_MODEL_ID",
    "DisabledEmbeddingProvider",
    "EmbeddingProvider",
    "FixtureEmbeddingProvider",
]

FIXTURE_MODEL_ID: Final = "fixture-hash-embedding"
FIXTURE_DIMENSIONS: Final = 64
_TOKEN_RE = re.compile(r"[a-z0-9]+")


@runtime_checkable
class EmbeddingProvider(Protocol):
    """Turns typed texts into vectors of one space. Never receives anything else."""

    @property
    def name(self) -> str: ...

    @property
    def enabled(self) -> bool: ...

    @property
    def space(self) -> EmbeddingSpace: ...

    async def embed(self, texts: Sequence[EmbeddingInput], purpose: Purpose) -> EmbeddingBatch: ...


class DisabledEmbeddingProvider:
    """The default: reports disabled (with a reason) and embeds nothing."""

    def __init__(self, reason: str | None = None) -> None:
        self.reason = reason
        self._space = EmbeddingSpace("none", 1, "0")

    @property
    def name(self) -> str:
        return "disabled"

    @property
    def enabled(self) -> bool:
        return False

    @property
    def space(self) -> EmbeddingSpace:
        return self._space

    async def embed(self, texts: Sequence[EmbeddingInput], purpose: Purpose) -> EmbeddingBatch:
        raise EmbeddingError(EMBEDDING_DISABLED, "the embedding provider is disabled")


def _bucket(token: str, salt: str) -> tuple[int, float]:
    digest = hashlib.sha256(f"{salt}:{token}".encode()).digest()
    index = int.from_bytes(digest[:4], "big") % FIXTURE_DIMENSIONS
    sign = 1.0 if digest[4] & 1 else -1.0
    return index, sign


def _fixture_vector(text: str) -> Vector:
    acc = [0.0] * FIXTURE_DIMENSIONS
    for token in _TOKEN_RE.findall(text.lower()):
        idx, sign = _bucket(token, "w")
        acc[idx] += sign
        padded = f"^{token}$"
        for i in range(len(padded) - 2):  # character trigrams give near words some overlap
            idx, sign = _bucket(padded[i : i + 3], "t")
            acc[idx] += 0.35 * sign
    norm = math.sqrt(sum(v * v for v in acc))
    if norm == 0.0:
        acc[0], norm = 1.0, 1.0
    return tuple(round(v / norm, 9) for v in acc)


class FixtureEmbeddingProvider:
    """Deterministic hash embedding. Test and local use only; not a semantic model."""

    def __init__(self) -> None:
        self._space = EmbeddingSpace(FIXTURE_MODEL_ID, FIXTURE_DIMENSIONS, "1")
        self.calls = 0

    @property
    def name(self) -> str:
        return "fixture"

    @property
    def enabled(self) -> bool:
        return True

    @property
    def space(self) -> EmbeddingSpace:
        return self._space

    async def embed(self, texts: Sequence[EmbeddingInput], purpose: Purpose) -> EmbeddingBatch:
        require_inputs(texts, purpose)
        self.calls += 1
        return EmbeddingBatch(self._space, tuple(_fixture_vector(t.text) for t in texts))
