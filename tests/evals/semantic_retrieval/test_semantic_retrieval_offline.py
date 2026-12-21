"""The offline retrieval comparison is deterministic and honestly labelled (PRP-135 item 7)."""

from __future__ import annotations

import asyncio
import json

from semantic_eval_runner import EVIDENCE_PATH, LABEL, render, run_eval


def test_results_are_labelled_and_reproducible() -> None:
    first = asyncio.run(run_eval())
    second = asyncio.run(run_eval())
    assert first == second  # deterministic: no clock, no randomness, no network
    assert first["label"] == LABEL == "plumbing check, not a quality claim"
    assert first["provider"] == "fixture-hash-embedding"
    assert first["questions"] >= 10
    for mode in ("lexical", "hybrid"):
        assert set(first[mode]) >= {"recall_at_1", "recall_at_3", "recall_at_5"}
    assert all(r["hybrid_ranking"] == "hybrid" for r in first["per_question"])
    assert "quality" not in json.dumps(first["open"]).replace("quality claim", "")


def test_committed_evidence_matches_a_fresh_run() -> None:
    assert EVIDENCE_PATH.is_file(), (
        "run python tests/evals/semantic_retrieval/semantic_eval_runner.py"
    )
    assert EVIDENCE_PATH.read_text(encoding="utf-8") == render(asyncio.run(run_eval()))
