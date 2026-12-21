"""The ``embedding`` signal of the agent matcher (PRP-135 item 6): pure, no I/O.

Reads the per-hit ``vector_score`` that a hybrid ``AuthorizedSearch`` returns, so the matcher needs
no embedding client of its own. Unknown is never 0: with no vector leg (provider off, failed or
timed out) the signal is unobserved and ``combine`` renormalises over the other signals.

NOT WIRED YET. Two things outside this PRP's ownership block it: the contract enum
``signal_name`` in ``agent-match-response.schema.json`` (and ``signals_unavailable`` ``maxItems``
of 8) has no ``embedding`` value and ``AgentMatchSignal`` rejects it; and ``AgentMatcher``
(``matching/service.py``) keeps only ``hit.score`` and builds the weights in ``settings.py``.
With the provider off nothing changes, which is the PRP-72 behaviour the golden tests pin.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Final

from .models import SignalValue

__all__ = ["EMBEDDING_SIGNAL", "embedding_signal"]

EMBEDDING_SIGNAL: Final = "embedding"


def embedding_signal(
    entity_id: str, vector_scores: Mapping[str, float | None] | None
) -> SignalValue:
    """Cosine similarity of the candidate to the task text, clipped to 0..1.

    ``vector_scores`` maps entity id to the hit's ``vector_score`` (``None`` when the hit had none),
    or is ``None`` when the search ran no vector leg. A candidate the vector leg did not return is
    an observed 0, like ``lexical_signal``.
    """
    if vector_scores is None:
        return SignalValue(signal=EMBEDDING_SIGNAL, value=None, detail_code="embedding_unavailable")
    score = vector_scores.get(entity_id)
    if score is None or score <= 0.0:
        return SignalValue(signal=EMBEDDING_SIGNAL, value=0.0, detail_code="no_embedding_hit")
    return SignalValue(
        signal=EMBEDDING_SIGNAL, value=min(1.0, float(score)), detail_code="embedding_hit"
    )
