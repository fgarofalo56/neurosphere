"""Value types, reason codes and errors of the embedding port (PRP-135).

Reason codes are closed machine-readable strings. Error messages are fixed text: they never carry
an input text, a vector, a host, a token or a response body.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final, Literal

__all__ = [
    "EMBEDDING_BUDGET_EXHAUSTED",
    "EMBEDDING_CAPABILITY_UNAVAILABLE",
    "EMBEDDING_DISABLED",
    "EMBEDDING_MODEL_MISMATCH",
    "EMBEDDING_PROVIDER_ERROR",
    "EMBEDDING_TIMEOUT",
    "EmbeddingBatch",
    "EmbeddingError",
    "EmbeddingInputRefused",
    "EmbeddingSpace",
    "Purpose",
    "Vector",
]

EMBEDDING_BUDGET_EXHAUSTED: Final = "embedding_budget_exhausted"
EMBEDDING_CAPABILITY_UNAVAILABLE: Final = "embedding_capability_unavailable"
EMBEDDING_MODEL_MISMATCH: Final = "embedding_model_mismatch"
EMBEDDING_TIMEOUT: Final = "embedding_timeout"
EMBEDDING_DISABLED: Final = "embedding_disabled"
EMBEDDING_PROVIDER_ERROR: Final = "embedding_provider_error"

Purpose = Literal["catalog", "docs", "task"]
Vector = tuple[float, ...]


class EmbeddingError(Exception):
    """An embedding step failed. ``reason`` is a closed code; the message is fixed text."""

    def __init__(self, reason: str, message: str | None = None) -> None:
        super().__init__(message or reason)
        self.reason = reason


class EmbeddingInputRefused(EmbeddingError):  # noqa: N818 - named for what happened
    """An input is not one of the three typed inputs (or does not match the purpose)."""

    def __init__(self) -> None:
        super().__init__(
            "embedding_input_refused", "only catalog, docs passage and task text may be embedded"
        )


@dataclass(frozen=True, slots=True)
class EmbeddingSpace:
    """The vector space a vector lives in. Vectors of different spaces are never compared."""

    model_id: str
    dimensions: int
    version: str


@dataclass(frozen=True, slots=True)
class EmbeddingBatch:
    """One vector per input, in input order, all in ``space``."""

    space: EmbeddingSpace
    vectors: tuple[Vector, ...]
