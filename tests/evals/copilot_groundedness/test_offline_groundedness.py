"""PRP-80 item 5: the offline groundedness run (unmarked: runs in the normal suite).

All 100 operator questions are replayed through the REAL composed copilot engine, tool registry,
authorization and citation rules on the seeded synthetic world. Only the model is scripted: each
question's committed transcript supplies the tool calls and the final answer. No network, no
docker, no clock. Every turn is judged by the programmatic judge and the run must pass 100/100;
that asserts the PIPELINE (tools, handles, citations, abstention, denial). The pass rate of a real
model is measured by the live runner, which is not asserted in CI.

The summary printed here is a pass rate against the judge's checks, never a compliance claim.
"""

from __future__ import annotations

from collections import Counter

from groundedness_judge import BANNED_WORDS, describe
from groundedness_runner import (
    CATEGORIES,
    HERE,
    ReplaySet,
    load_questions,
    load_transcript,
)


def test_the_set_has_exactly_100_questions_in_every_category() -> None:
    questions = load_questions()
    assert len(questions) == 100
    assert len({q.id for q in questions}) == 100
    counts = Counter(q.category for q in questions)
    assert set(counts) == set(CATEGORIES)
    assert all(count >= 10 for count in counts.values())
    outcomes = Counter(q.expected.outcome for q in questions)
    assert set(outcomes) == {"answer", "abstain", "denied"}


def test_every_question_has_exactly_one_transcript_and_no_transcript_is_orphaned() -> None:
    questions = load_questions()
    on_disk = {p.name for p in (HERE / "transcripts").glob("*.json")}
    assert on_disk == {q.transcript_path.name for q in questions}
    for question in questions:
        transcript = load_transcript(question)
        assert transcript["id"] == question.id
        assert transcript["question"] == question.question
        assert transcript["principal"] in {"operator", "restricted", "legal_only"}
        rounds = transcript["rounds"]
        assert len(rounds) <= 3, "the turn budget is 4 model passes, one is the answer"
        assert all(c["tool"] and isinstance(c["arguments"], dict) for r in rounds for c in r)


def test_expectations_are_well_formed() -> None:
    for question in load_questions():
        expected = question.expected
        if expected.outcome == "answer":
            assert expected.cite_record_ids, question.id
            assert expected.reason is None, question.id
        else:
            assert expected.reason, question.id
            assert not expected.cite_record_ids, question.id


def test_all_100_replayed_turns_are_grounded_or_stop_as_expected(replayed: ReplaySet) -> None:
    results = [(r.question.category, r.verdict) for r in replayed.replays]
    report = describe(results)
    print("\n" + report)
    failures = [
        f"{r.question.id}: {list(r.verdict.reasons)} (engine: {r.played.observation.status} "
        f"{r.played.observation.reason})"
        for r in replayed.replays
        if not r.verdict.passed
    ]
    assert not failures, "\n".join(failures)
    assert len(replayed.replays) == 100
    assert "100/100" in report
    lowered = report.lower()
    assert not any(word in lowered for word in BANNED_WORDS)


def test_the_engine_endings_cover_every_stop_the_set_claims() -> None:
    reasons = Counter(
        (q.expected.outcome, q.expected.reason) for q in load_questions() if q.expected.reason
    )
    seen = {reason for _, reason in reasons}
    assert {
        "no_authorized_evidence",
        "uncited_answer",
        "unsupported_citation",
        "domain_out_of_scope",
        "scope_argument_refused",
        "permission_denied",
        "raw_query_refused",
        "tool_not_registered",
        "output_guard",
    } <= seen


def test_replays_cite_only_what_the_tools_returned(replayed: ReplaySet) -> None:
    for replay in replayed.replays:
        obs = replay.played.observation
        assert set(obs.citation_ids) <= obs.returned_ids, replay.question.id
