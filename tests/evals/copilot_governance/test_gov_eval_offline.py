"""PRP-116 criterion 8: the offline governance cases (unmarked: runs in the normal suite).

Every case in ``cases.yaml`` is replayed through the real copilot engine with the governance tools
bound on a synthetic world; only the model is recorded. Answers must carry citations of the
expected kind that resolve to records a tool returned; abstentions cite nothing; a denial ends
the turn with a denied event carrying the reason. No case may leak the interaction-content canary
to the model or the SSE wire.
"""

from __future__ import annotations

import pytest
from gov_eval_runner import CANARY, Case, load_cases, replay
from neurosphere_api.copilot.models import CitationEvent

CASES = load_cases()


def test_the_cases_cover_the_criterion_8_questions() -> None:
    questions = " ".join(c.question.lower() for c in CASES)
    for phrase in (
        "violate the pii policy",
        "why was violation",
        "ssn findings",
        "show the trail",
        "show me the prompt",
    ):
        assert phrase in questions, phrase
    assert len({c.id for c in CASES}) == len(CASES)


@pytest.mark.parametrize("case", CASES, ids=[c.id for c in CASES])
async def test_case(case: Case) -> None:
    replayed = await replay(case)
    citations = [e.payload for e in replayed.turn.of("citation")]
    assert all(isinstance(c, CitationEvent) for c in citations)
    expected = case.expected
    if expected["outcome"] == "answer":
        assert citations, case.id
        kinds = {c.kind for c in citations if isinstance(c, CitationEvent)}
        assert kinds <= set(expected["cite_kinds"]), (case.id, kinds)
        for citation in citations:
            assert isinstance(citation, CitationEvent)
            assert citation.record_id in replayed.world.known_ids, case.id  # resolves
    else:
        assert not citations, case.id
    if expected["outcome"] == "denied":
        terminal = replayed.turn.terminal  # a refusal ends the turn with a denied event
        assert terminal.name == "denied", case.id
        assert getattr(terminal.payload, "reason_code", None) == expected["reason"], case.id
    assert CANARY not in replayed.tool_text
    assert CANARY not in replayed.wire
    assert "content_ref" not in replayed.tool_text
