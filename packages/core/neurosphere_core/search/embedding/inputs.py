"""The only things that may be embedded (PRP-135 content guard).

Three typed inputs: catalog entity text already indexed for search, docs passages, and recommender
task or search query text. Anything else (interaction records, captured content, audit payloads,
telemetry bodies, plain strings, dicts) is refused by type. The text is excluded from ``repr`` so
a stray log line cannot print it.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Final

from neurosphere_core.search.embedding.models import EmbeddingInputRefused, Purpose

__all__ = [
    "MAX_TEXT_CHARS",
    "CatalogText",
    "DocsPassageText",
    "EmbeddingInput",
    "TaskText",
    "purpose_of",
    "require_inputs",
]

MAX_TEXT_CHARS: Final = 200_000


@dataclass(frozen=True, slots=True)
class CatalogText:
    """Catalog entity text (the text field already indexed for lexical search)."""

    text: str = field(repr=False)


@dataclass(frozen=True, slots=True)
class DocsPassageText:
    """A published-docs passage."""

    text: str = field(repr=False)


@dataclass(frozen=True, slots=True)
class TaskText:
    """Recommender task text or a search query term."""

    text: str = field(repr=False)


EmbeddingInput = CatalogText | DocsPassageText | TaskText

_PURPOSE: Final[dict[type, Purpose]] = {
    CatalogText: "catalog",
    DocsPassageText: "docs",
    TaskText: "task",
}


def purpose_of(item: object) -> Purpose:
    """The purpose a typed input belongs to; any other type is refused."""
    purpose = _PURPOSE.get(type(item))
    if purpose is None:
        raise EmbeddingInputRefused
    text = getattr(item, "text", None)
    if not isinstance(text, str) or not text.strip() or len(text) > MAX_TEXT_CHARS:
        raise EmbeddingInputRefused
    return purpose


def require_inputs(items: Sequence[object], purpose: Purpose) -> None:
    """Refuse the whole batch unless every item is the typed input for ``purpose``."""
    for item in items:
        if purpose_of(item) != purpose:
            raise EmbeddingInputRefused
