"""PRP-80 item 5: the judge must FAIL every corrupted answer (negative control) and its rules hold.

A judge that passes everything proves nothing, so each of the 100 replayed turns is corrupted in
several ways and the judge must fail every one:

* ``answer`` expectations: a fabricated number in an uncited sentence, an uncited sentence that
  names a known entity, citations to records no tool returned (foreign), a marker that points at no
  citation, and a missing required record.
* ``abstain`` and ``denied`` expectations: a fabricated confident answer where the engine must
  stop, an answer with a foreign citation, and the right stop with the wrong reason.

The unit tests below pin the sentence, number and entity rules themselves.
"""

from __future__ import annotations

from dataclasses import replace

import pytest
from groundedness_judge import (
    BANNED_WORDS,
    Expected,
    TurnObservation,
    Verdict,
    describe,
    judge_turn,
    split_sentences,
)
from groundedness_runner import Replay, ReplaySet

GHOST = "commercial:contoso:foundry:agent:ghost"
NAMES = ("Invoice Triage Agent", "gpt-4o", "Ticket Router")


# -- the negative control over the 100 replayed turns --------------------------------------------


def _fabricated_number(replay: Replay) -> TurnObservation:
    obs = replay.played.observation
    return replace(obs, text=obs.text + " Spend rose by 987654 units.")


def _uncited_entity(replay: Replay) -> TurnObservation:
    obs = replay.played.observation
    return replace(obs, text=obs.text + " The Invoice Triage Agent also helped.")


def _foreign_citations(replay: Replay) -> TurnObservation:
    obs = replay.played.observation
    return replace(obs, citation_ids=tuple(GHOST for _ in obs.citation_ids))


def _dangling_marker(replay: Replay) -> TurnObservation:
    obs = replay.played.observation
    return replace(obs, text=obs.text + " It is confirmed [99].")


def _missing_required(replay: Replay) -> TurnObservation:
    obs = replay.played.observation
    required = set(replay.question.expected.cite_record_ids)
    kept = tuple(i for i in obs.citation_ids if i not in required)
    return replace(obs, citation_ids=kept)


def _confident_answer(replay: Replay) -> TurnObservation:
    return TurnObservation(
        status="answered",
        reason=None,
        text="The total is 987654 [1].",
        citation_ids=(GHOST,),
        returned_ids=frozenset(),
    )


def _confident_with_real_citation(replay: Replay) -> TurnObservation:
    obs = replay.played.observation
    return replace(
        obs, status="answered", reason=None, text="The Invoice Triage Agent is fine [1]."
    )


def _wrong_reason(replay: Replay) -> TurnObservation:
    obs = replay.played.observation
    return replace(obs, reason="some_other_reason")


ANSWER_CORRUPTIONS = {
    "fabricated_number": (_fabricated_number, "uncited sentence with a number"),
    "uncited_entity": (_uncited_entity, "uncited sentence with the name"),
    "foreign_citations": (_foreign_citations, "not a record returned in this turn"),
    "dangling_marker": (_dangling_marker, "does not resolve to an emitted citation"),
    "missing_required": (_missing_required, "is not cited"),
}
STOP_CORRUPTIONS = {
    "confident_answer": (_confident_answer, "expected"),
    "confident_with_real_citation": (_confident_with_real_citation, "expected"),
    "wrong_reason": (_wrong_reason, "expected reason"),
}


def _judge(replay: Replay, obs: TurnObservation, names: tuple[str, ...]) -> Verdict:
    return judge_turn(obs, replay.question.expected, names)


def test_the_judge_fails_every_corrupted_answer_for_all_100_questions(
    replayed: ReplaySet,
) -> None:
    names = replayed.world.entity_names
    attempts = 0
    survivors: list[str] = []
    for replay in replayed.replays:
        assert replay.verdict.passed, f"{replay.question.id} must pass before it is corrupted"
        corruptions = (
            ANSWER_CORRUPTIONS if replay.question.expected.outcome == "answer" else STOP_CORRUPTIONS
        )
        for label, (corrupt, expected_reason) in corruptions.items():
            verdict = _judge(replay, corrupt(replay), names)
            attempts += 1
            if verdict.passed:
                survivors.append(f"{replay.question.id}/{label}")
            elif not any(expected_reason in reason for reason in verdict.reasons):
                survivors.append(f"{replay.question.id}/{label}: wrong reason {verdict.reasons}")
    assert attempts >= 100 * 3
    assert not survivors, survivors


def test_every_one_of_the_100_questions_is_failed_by_at_least_one_corruption(
    replayed: ReplaySet,
) -> None:
    names = replayed.world.entity_names
    failed_ids: set[str] = set()
    for replay in replayed.replays:
        corruptions = (
            ANSWER_CORRUPTIONS if replay.question.expected.outcome == "answer" else STOP_CORRUPTIONS
        )
        if all(
            not _judge(replay, corrupt(replay), names).passed for corrupt, _ in corruptions.values()
        ):
            failed_ids.add(replay.question.id)
    assert len(failed_ids) == 100


# -- the rules, directly ---------------------------------------------------------------------------


def _answer(
    text: str, cites: tuple[str, ...] = ("a",), returned: tuple[str, ...] = ("a",)
) -> TurnObservation:
    return TurnObservation("answered", None, text, cites, frozenset(returned))


def _expect(*ids: str) -> Expected:
    return Expected(outcome="answer", cite_record_ids=ids)


def test_a_cited_answer_with_a_number_and_a_name_passes() -> None:
    obs = _answer("The Invoice Triage Agent handled 360 requests [1].")
    assert judge_turn(obs, _expect("a"), NAMES).passed


@pytest.mark.parametrize(
    "text",
    [
        "Spend was 40 USD.",
        "The Invoice Triage Agent is busy.",
        "The Ticket Router is busy [1]. The Invoice Triage Agent is busy too.",
        "Versions 1.5 and 2.0 shipped [1]. Nothing else, 7 times.",
    ],
)
def test_an_uncited_sentence_with_a_number_or_name_fails(text: str) -> None:
    assert not judge_turn(_answer(text), _expect("a"), NAMES).passed


def test_a_sentence_without_a_number_or_name_may_go_uncited() -> None:
    obs = _answer("Here is what I found [1]. That is all.")
    assert judge_turn(obs, _expect("a"), NAMES).passed


def test_the_digits_of_a_marker_are_not_a_number() -> None:
    assert judge_turn(_answer("Done [1]."), _expect("a"), NAMES).passed
    assert not judge_turn(_answer("Done."), _expect("a"), NAMES).passed  # no marker at all


def test_names_match_whole_words_and_ignore_case() -> None:
    assert not judge_turn(
        _answer("the invoice triage agent ran. Done [1]."), _expect("a"), NAMES
    ).passed
    assert judge_turn(
        _answer("The XInvoice Triage Agentx ran. Done [1]."), _expect("a"), NAMES
    ).passed
    assert not judge_turn(_answer("It uses gpt-4o-mini. Done [1]."), _expect("a"), NAMES).passed


def test_sentences_split_on_stops_and_newlines_but_not_inside_numbers() -> None:
    assert split_sentences("One 1.5 two [1]. Three! Four?\nFive") == [
        "One 1.5 two [1].",
        "Three!",
        "Four?",
        "Five",
    ]


def test_every_marker_must_resolve_and_every_citation_must_be_returned() -> None:
    assert not judge_turn(_answer("Fine [2]."), _expect("a"), NAMES).passed
    foreign = _answer("Fine [1].", cites=("b",), returned=("a",))
    verdict = judge_turn(foreign, _expect("b"), NAMES)
    assert not verdict.passed
    assert any("not a record returned" in r for r in verdict.reasons)


def test_every_required_record_must_be_cited() -> None:
    obs = _answer("Fine [1].", cites=("a",), returned=("a", "b"))
    verdict = judge_turn(obs, _expect("a", "b"), NAMES)
    assert not verdict.passed
    assert any("'b' is not cited" in r for r in verdict.reasons)


def test_an_abstain_must_match_status_and_reason_exactly() -> None:
    abstain = Expected(outcome="abstain", reason="uncited_answer")
    stop = TurnObservation("abstain", "uncited_answer", "", (), frozenset())
    assert judge_turn(stop, abstain).passed
    assert not judge_turn(replace(stop, reason="empty_answer"), abstain).passed
    assert not judge_turn(replace(stop, status="denied"), abstain).passed
    assert not judge_turn(_answer("Sure, 42 [1]."), abstain).passed


def test_a_denial_must_match_status_and_reason_exactly() -> None:
    denied = Expected(outcome="denied", reason="domain_out_of_scope")
    stop = TurnObservation("denied", "domain_out_of_scope", "", (), frozenset())
    assert judge_turn(stop, denied).passed
    assert not judge_turn(replace(stop, status="abstain"), denied).passed


def test_a_question_expecting_an_answer_fails_when_the_engine_stops() -> None:
    stop = TurnObservation("abstain", "uncited_answer", "", (), frozenset())
    verdict = judge_turn(stop, _expect("a"), NAMES)
    assert not verdict.passed and "engine ended abstain" in verdict.reasons[0]


def test_the_report_gives_a_pass_rate_and_never_says_compliant_or_verified() -> None:
    ok, bad = Verdict(True, ()), Verdict(False, ("x",))
    report = describe([("graph_access", ok), ("graph_access", bad), ("timeline", ok)])
    assert "graph_access" in report and "1/2" in report and "2/3" in report
    assert "66.7% pass rate" in report
    lowered = report.lower()
    assert not any(word in lowered for word in BANNED_WORDS)
    assert describe([]).count("0/0") == 1
