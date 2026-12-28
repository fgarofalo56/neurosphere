"""``AgentVectorSimilarity``: a structural ``SimilaritySignalProvider`` over stored vectors.

The duplicates job (``recommendations/duplicates``) asks ``similarity(agent_a, agent_b)`` only about
agents already inside the caller's scope. This adapter returns cosine similarity clipped to 0..1,
or ``None`` when either agent has no vector (the signal is then unobserved for that pair).
Wiring it into the worker role is a separate step (``workers/runtime/factories.py`` is not owned
by PRP-135).
"""

from __future__ import annotations

import math
from collections.abc import Callable

from neurosphere_core.search.embedding.models import Vector

__all__ = ["AgentVectorSimilarity"]


class AgentVectorSimilarity:
    def __init__(self, vector_of: Callable[[str], Vector | None]) -> None:
        self._vector_of = vector_of

    def similarity(self, agent_a: str, agent_b: str) -> float | None:
        a = self._vector_of(agent_a)
        b = self._vector_of(agent_b)
        if a is None or b is None or len(a) != len(b):
            return None
        return min(1.0, max(0.0, math.sumprod(a, b)))
