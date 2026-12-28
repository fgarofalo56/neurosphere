"""Offline lexical-versus-hybrid retrieval over the PRP-80 docs questions (PRP-135 item 7).

Runs the ``docs_howto`` groundedness questions through ``DocsCorpus`` (BM25) and
``HybridDocsSearcher`` (BM25 plus passage vectors fused by RRF) over the groundedness docs site.
The embedding provider is the deterministic ``Fixture`` hash provider, so every number here is a
PLUMBING CHECK, NOT A QUALITY CLAIM: it shows the legs, fusion and metrics run end to end and are
reproducible. It says nothing about how a real embedding model ranks; that needs the live run
(operator-gated, PRP-136) and is OPEN.
"""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

import yaml
from neurosphere_core.copilot.retrieval import DocsCorpus
from neurosphere_core.copilot.retrieval.hybrid import HybridDocsSearcher
from neurosphere_core.search.embedding import (
    EmbeddingBudget,
    EmbeddingService,
    FixtureEmbeddingProvider,
)

ROOT: Final = Path(__file__).resolve().parents[3]
GROUNDEDNESS: Final = ROOT / "tests" / "evals" / "copilot_groundedness"
EVIDENCE_DATE: Final = "2026-12-21"
EVIDENCE_PATH: Final = (
    ROOT / "docs" / "evidence" / "semantic-retrieval" / EVIDENCE_DATE / "results.json"
)
LABEL: Final = "plumbing check, not a quality claim"
KS: Final = (1, 3, 5)
BUILT_AT: Final = datetime(2026, 12, 3, tzinfo=UTC)
DEPTH: Final = 20
BASE_URL: Final = "https://docs.example.invalid/neurosphere/"


def load_questions() -> list[dict[str, Any]]:
    raw = yaml.safe_load((GROUNDEDNESS / "questions.yaml").read_text(encoding="utf-8"))
    return [
        q
        for q in raw
        if q["category"] == "docs_howto"
        and q["expected"]["outcome"] == "answer"
        and all(str(i).startswith("doc:") for i in q["expected"]["cite_record_ids"])
    ]


def _rank(ids: list[str], expected: list[str]) -> int | None:
    for position, passage_id in enumerate(ids, start=1):
        if passage_id in expected:
            return position
    return None


def _summary(ranks: list[int | None]) -> dict[str, Any]:
    n = len(ranks)
    out: dict[str, Any] = {
        f"recall_at_{k}": round(sum(1 for r in ranks if r and r <= k) / n, 4) for k in KS
    }
    found = [r for r in ranks if r is not None]
    out["mean_rank_of_expected_source"] = round(sum(found) / len(found), 4) if found else None
    out["not_found_within_depth"] = n - len(found)
    return out


async def run_eval() -> dict[str, Any]:
    corpus = DocsCorpus.load(GROUNDEDNESS / "docs_site", BASE_URL, clock=lambda: BUILT_AT)
    service = EmbeddingService(FixtureEmbeddingProvider(), EmbeddingBudget())
    hybrid = HybridDocsSearcher(corpus, service)
    rows: list[dict[str, Any]] = []
    lex_ranks: list[int | None] = []
    hyb_ranks: list[int | None] = []
    for q in load_questions():
        expected = list(q["expected"]["cite_record_ids"])
        lex = [p.passage_id for p in corpus.search(q["question"], DEPTH)]
        ranked = await hybrid.search_ranked(q["question"], DEPTH)
        hyb = [p.passage_id for p in ranked.passages]
        lr, hr = _rank(lex, expected), _rank(hyb, expected)
        lex_ranks.append(lr)
        hyb_ranks.append(hr)
        rows.append(
            {
                "id": q["id"],
                "lexical_rank": lr,
                "hybrid_rank": hr,
                "hybrid_ranking": ranked.ranking,
                "fallback_reason": ranked.fallback_reason,
            }
        )
    return {
        "label": LABEL,
        "provider": "fixture-hash-embedding",
        "date": EVIDENCE_DATE,
        "questions": len(rows),
        "passages": corpus.passage_count,
        "depth": DEPTH,
        "lexical": _summary(lex_ranks),
        "hybrid": _summary(hyb_ranks),
        "per_question": rows,
        "open": "live run with a real embedding deployment (PRP-136) has not happened",
    }


def render(results: dict[str, Any]) -> str:
    return json.dumps(results, indent=2, sort_keys=True) + "\n"


if __name__ == "__main__":
    out = asyncio.run(run_eval())
    EVIDENCE_PATH.parent.mkdir(parents=True, exist_ok=True)
    EVIDENCE_PATH.write_text(render(out), encoding="utf-8", newline="\n")
    print(json.dumps({k: out[k] for k in ("label", "lexical", "hybrid")}, indent=2))
