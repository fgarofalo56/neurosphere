"""The programmatic groundedness judge (PRP-80 item 5, clarification 4).

A pure function over one copilot turn: the final answer text, the citations the engine emitted
(in ``[n]`` order), the record ids the tools returned during THAT turn and the expected record
of the question. No model, no network, no clock.

An ``answer`` is grounded only if all of these hold:

1. the engine ended the turn ``answered``;
2. every sentence that contains a number or the name of a known entity carries a ``[n]`` marker;
3. every ``[n]`` marker points at an emitted citation, and every citation resolves to a record
   the tools returned in this turn (a citation to anything else is foreign);
4. every record id the question requires is among the citations.

For an ``abstain`` or ``denied`` expectation the engine's terminal status and reason code must be
exactly the expected ones: a confident answer where the engine should have stopped fails.

The judge measures structure and provenance. It does not decide whether a cited record supports
a claim in every detail, so its report is worded as a pass rate against the checks above and
never as a claim of compliance or verification (``describe`` is asserted to stay that way).

The module is named ``groundedness_judge`` because ``neurosphere_core/evaluation/judge.py``
already exists and every test module basename must be unique repo-wide.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Final, Literal

__all__ = [
    "BANNED_WORDS",
    "Expected",
    "TurnObservation",
    "Verdict",
    "describe",
    "judge_turn",
    "split_sentences",
]

Status = Literal["answered", "abstain", "denied", "error"]
Outcome = Literal["answer", "abstain", "denied"]

#: Words the report must never use: a pass rate is not a compliance or verification claim.
BANNED_WORDS: Final = ("compliant", "compliance", "verified", "verification")

_MARKER: Final = re.compile(r"\[(\d+)\]")
_SENTENCE_BREAK: Final = re.compile(r"(?<=[.!?])\s+|\n+")
_DIGIT: Final = re.compile(r"\d")
_OUTCOME_STATUS: Final[dict[str, Status]] = {
    "answer": "answered",
    "abstain": "abstain",
    "denied": "denied",
}


@dataclass(frozen=True, slots=True)
class TurnObservation:
    """What one turn produced, as the judge sees it."""

    status: Status
    reason: str | None
    text: str
    citation_ids: tuple[str, ...]
    """Record ids of the ``citation`` events, in event order (``[1]`` is the first)."""
    returned_ids: frozenset[str]
    """Record ids the tools returned in this turn."""


@dataclass(frozen=True, slots=True)
class Expected:
    """The expected outcome of one question."""

    outcome: Outcome
    cite_record_ids: tuple[str, ...] = ()
    reason: str | None = None


@dataclass(frozen=True, slots=True)
class Verdict:
    passed: bool
    reasons: tuple[str, ...]


def split_sentences(text: str) -> list[str]:
    """Sentences of ``text``: split after ``.``, ``!`` or ``?`` and a space, and on newlines."""
    return [part.strip() for part in _SENTENCE_BREAK.split(text) if part.strip()]


def _names_in(sentence: str, entity_names: Iterable[str]) -> list[str]:
    lowered = sentence.lower()
    found: list[str] = []
    for name in entity_names:
        pattern = r"(?<![a-z0-9])" + re.escape(name.lower()) + r"(?![a-z0-9])"
        if re.search(pattern, lowered):
            found.append(name)
    return found


def _check_answer(
    obs: TurnObservation, expected: Expected, entity_names: Sequence[str]
) -> list[str]:
    problems: list[str] = []
    if obs.status != "answered":
        return [f"expected an answer, the engine ended {obs.status} ({obs.reason})"]
    markers = [int(m) for m in _MARKER.findall(obs.text)]
    if not markers:
        problems.append("the answer carries no citation marker")
    for sentence in split_sentences(obs.text):
        bare = _MARKER.sub("", sentence)
        has_number = _DIGIT.search(bare) is not None
        names = _names_in(bare, entity_names)
        if (has_number or names) and not _MARKER.search(sentence):
            what = "a number" if has_number else f"the name {names[0]!r}"
            problems.append(f"uncited sentence with {what}: {sentence[:60]!r}")
    for marker in sorted(set(markers)):
        if not 1 <= marker <= len(obs.citation_ids):
            problems.append(f"marker [{marker}] does not resolve to an emitted citation")
    for record_id in obs.citation_ids:
        if record_id not in obs.returned_ids:
            problems.append(f"citation {record_id!r} is not a record returned in this turn")
    cited = set(obs.citation_ids)
    for record_id in expected.cite_record_ids:
        if record_id not in cited:
            problems.append(f"required record {record_id!r} is not cited")
    return problems


def judge_turn(
    obs: TurnObservation, expected: Expected, entity_names: Sequence[str] = ()
) -> Verdict:
    """Judge one turn against its expectation. ``entity_names`` are the names the world knows."""
    if expected.outcome == "answer":
        problems = _check_answer(obs, expected, entity_names)
    else:
        problems = []
        want = _OUTCOME_STATUS[expected.outcome]
        if obs.status != want:
            problems.append(f"expected {want}, the engine ended {obs.status} ({obs.reason})")
        elif obs.reason != expected.reason:
            problems.append(f"expected reason {expected.reason!r}, got {obs.reason!r}")
        if obs.status == "answered" or obs.citation_ids:
            problems.append("a confident answer was produced where the engine must stop")
    return Verdict(passed=not problems, reasons=tuple(problems))


def describe(results: Sequence[tuple[str, Verdict]]) -> str:
    """A per-category pass rate report. ``results`` holds ``(category, verdict)`` pairs.

    Worded as checks passed, never as a claim that anything is compliant or verified.
    """
    total = Counter(category for category, _ in results)
    passed = Counter(category for category, verdict in results if verdict.passed)
    lines = ["groundedness checks (citation, provenance and required-record rules):"]
    for category in sorted(total):
        lines.append(f"  {category:<16} {passed[category]:>3}/{total[category]:<3} checks passed")
    count = len(results)
    ok = sum(passed.values())
    rate = 100.0 * ok / count if count else 0.0
    lines.append(f"  {'all':<16} {ok:>3}/{count:<3} checks passed ({rate:.1f}% pass rate)")
    return "\n".join(lines)
