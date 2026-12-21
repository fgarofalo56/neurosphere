"""Reciprocal rank fusion (PRP-135, clarification 4).

``score(id) = sum over lists of 1 / (RRF_K + rank)`` with a 1-based rank. ``RRF_K`` is OUR
constant (60, the commonly used value); it is not Azure AI Search's internal constant, which the
documentation does not state. Ties break by canonical id ascending. No tuned weights.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Final

__all__ = ["RRF_K", "rrf_fuse"]

RRF_K: Final = 60
_DECIMALS: Final = 9


def rrf_fuse(ranked_lists: Sequence[Sequence[str]], k: int = RRF_K) -> list[tuple[str, float]]:
    """Fuse ranked id lists (best first); each id counts once per list. Best first."""
    scores: dict[str, float] = {}
    for ranked in ranked_lists:
        seen: set[str] = set()
        rank = 0
        for item in ranked:
            if item in seen:
                continue
            seen.add(item)
            rank += 1
            scores[item] = scores.get(item, 0.0) + 1.0 / (k + rank)
    rounded = [(i, round(s, _DECIMALS)) for i, s in scores.items()]
    rounded.sort(key=lambda p: (-p[1], p[0]))
    return rounded
