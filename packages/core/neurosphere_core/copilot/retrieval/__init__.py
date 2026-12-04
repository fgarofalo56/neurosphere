"""Copilot retrieval: published-docs corpus (BM25) and, later, telemetry summaries."""

from neurosphere_core.copilot.retrieval.docs import (
    MAX_CORPUS_BYTES,
    MAX_DOC_CHUNKS,
    DocsCorpus,
    DocsCorpusError,
    DocsPassage,
    tokenize,
)
from neurosphere_core.copilot.retrieval.summaries import (
    MAX_SUMMARY_DOMAINS,
    SUMMARY_CACHE_SECONDS,
    SummaryBatch,
    TelemetrySummary,
    TelemetrySummaryBuilder,
)

__all__ = [
    "MAX_CORPUS_BYTES",
    "MAX_DOC_CHUNKS",
    "MAX_SUMMARY_DOMAINS",
    "SUMMARY_CACHE_SECONDS",
    "DocsCorpus",
    "DocsCorpusError",
    "DocsPassage",
    "SummaryBatch",
    "TelemetrySummary",
    "TelemetrySummaryBuilder",
    "tokenize",
]
