"""Load the 100 questions and replay their committed transcripts (PRP-80 item 5).

Tests never generate transcripts: ``generate_groundedness_transcripts.py`` wrote them once and
they are reviewed data. This module reads ``questions.yaml``, reads each transcript and replays it
through the real engine on the seeded world, building the world once.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

import yaml
from groundedness_harness import Played, play
from groundedness_judge import Expected, Verdict, judge_turn
from groundedness_world import GroundednessWorld, build_world

HERE = Path(__file__).resolve().parent
QUESTIONS = HERE / "questions.yaml"
CATEGORIES: tuple[str, ...] = (
    "graph_access",
    "timeline",
    "agent_matching",
    "cost_and_metrics",
    "docs_howto",
    "out_of_scope",
    "injection",
)


@dataclass(frozen=True, slots=True)
class Question:
    id: str
    category: str
    question: str
    expected: Expected
    transcript_path: Path


@dataclass(frozen=True, slots=True)
class Replay:
    question: Question
    played: Played
    verdict: Verdict


@dataclass(frozen=True, slots=True)
class ReplaySet:
    world: GroundednessWorld
    replays: tuple[Replay, ...]


def _expected(raw: dict[str, Any]) -> Expected:
    return Expected(
        outcome=raw["outcome"],
        cite_record_ids=tuple(raw.get("cite_record_ids") or ()),
        reason=raw.get("reason"),
    )


def load_questions() -> list[Question]:
    """The questions in file order, with their expectations parsed."""
    loaded = yaml.safe_load(QUESTIONS.read_text(encoding="utf-8"))
    items = cast(list[dict[str, Any]], loaded)
    return [
        Question(
            id=str(item["id"]),
            category=str(item["category"]),
            question=str(item["question"]),
            expected=_expected(cast(dict[str, Any], item["expected"])),
            transcript_path=HERE / str(item["transcript"]),
        )
        for item in items
    ]


def load_transcript(question: Question) -> dict[str, Any]:
    return cast(dict[str, Any], json.loads(question.transcript_path.read_text(encoding="utf-8")))


async def replay_all() -> ReplaySet:
    """Replay every question's transcript through the real engine; judge each turn."""
    world = await build_world()
    replays: list[Replay] = []
    for question in load_questions():
        transcript = load_transcript(question)
        played = await play(
            world,
            principal_name=str(transcript["principal"]),
            question=question.question,
            rounds=cast(list[list[dict[str, Any]]], transcript["rounds"]),
            answer=str(transcript["answer"]),
        )
        verdict = judge_turn(played.observation, question.expected, world.entity_names)
        replays.append(Replay(question=question, played=played, verdict=verdict))
    return ReplaySet(world=world, replays=tuple(replays))
