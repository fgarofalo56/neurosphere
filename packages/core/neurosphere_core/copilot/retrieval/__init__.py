"""Copilot retrieval: published-docs corpus (BM25) and, later, telemetry summaries."""

from neurosphere_core.copilot.retrieval.docs import (
    MAX_CORPUS_BYTES,
    MAX_DOC_CHUNKS,
    DocsCorpus,
    DocsCorpusError,
    DocsPassage,
    tokenize,
)

__all__ = [
    "MAX_CORPUS_BYTES",
    "MAX_DOC_CHUNKS",
    "DocsCorpus",
    "DocsCorpusError",
    "DocsPassage",
    "tokenize",
]
