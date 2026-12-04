"""Replay one scripted transcript through the REAL composed copilot engine (PRP-80 item 5).

A transcript is data: the tool calls a model would send, round by round, and the final answer
text that cites handles (``[cite:r1]``...) in issue order. ``play`` runs it on the seeded world
with the real engine, tool registry, authorization and citation rules; only the model is scripted.
The adapter also records the records the tools returned (read back from the tool turns the engine
hands the model), which is what the judge needs to decide whether a citation is foreign.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, cast

from copilot_api_harness import Turn, run_turn  # pyright: ignore[reportMissingImports]
from groundedness_judge import TurnObservation
from groundedness_world import (
    NOW,
    GroundednessWorld,
    legal_only_scope,
    operator_scope,
    restricted_scope,
)
from neurosphere_api.copilot import CopilotEngine, CopilotSettings
from neurosphere_api.copilot.models import AbstainEvent, CitationEvent, DeniedEvent, ErrorEvent
from neurosphere_core.copilot.models import (
    Completed,
    ModelEvent,
    ModelRequest,
    TextDelta,
    ToolCallRequested,
)
from neurosphere_core.copilot.models.protocol import AdapterDescriptor
from neurosphere_core.scope import IdentityScope

PRINCIPALS: dict[str, IdentityScope] = {}


def principal(name: str) -> IdentityScope:
    """The named principal's scope (built once)."""
    if not PRINCIPALS:
        PRINCIPALS.update(
            operator=operator_scope(), restricted=restricted_scope(), legal_only=legal_only_scope()
        )
    return PRINCIPALS[name]


@dataclass(frozen=True, slots=True)
class SeenRecord:
    """One record a tool returned in the turn, as the model was shown it."""

    handle: str
    record_id: str
    kind: str
    data: Mapping[str, Any]


@dataclass
class TranscriptAdapter:
    """A model that sends the scripted tool calls round by round, then the final answer.

    ``answer`` is either the final text or a callable that renders it from the records seen so far
    (the generator uses the second form once; stored transcripts always carry plain text).
    """

    rounds: Sequence[Sequence[Mapping[str, Any]]]
    answer: str | Callable[[Sequence[SeenRecord]], str]
    requests: list[ModelRequest] = field(default_factory=list[ModelRequest])
    _descriptor: AdapterDescriptor = field(
        default_factory=lambda: AdapterDescriptor(
            kind="fixture", name="groundedness-transcript", synthetic=True
        )
    )

    @property
    def descriptor(self) -> AdapterDescriptor:
        return self._descriptor

    async def stream(self, request: ModelRequest) -> AsyncIterator[ModelEvent]:
        index = len(self.requests)
        self.requests.append(request)
        if index < len(self.rounds):
            for position, scripted in enumerate(self.rounds[index]):
                yield ToolCallRequested(
                    call_id=f"call_{index}_{position}",
                    tool_name=str(scripted["tool"]),
                    arguments=dict(cast(Mapping[str, Any], scripted["arguments"])),
                )
            yield Completed(stop_reason="tool_calls")
        else:
            text = self.answer if isinstance(self.answer, str) else self.answer(self.seen())
            yield TextDelta(text=text)
            yield Completed(stop_reason="end_turn")

    def seen(self) -> list[SeenRecord]:
        """Records returned by the tools, parsed from the last request's tool turns."""
        if not self.requests:
            return []
        found: list[SeenRecord] = []
        for turn in self.requests[-1].turns:
            if turn.role != "tool":
                continue
            try:
                payload = json.loads(turn.content)
            except ValueError:
                continue
            records = payload.get("records") if isinstance(payload, dict) else None
            if not isinstance(records, list):
                continue
            for item in cast(list[Any], records):
                if isinstance(item, dict) and "cite_as" in item:
                    row = cast(dict[str, Any], item)
                    found.append(
                        SeenRecord(
                            handle=str(row["cite_as"]),
                            record_id=str(row["record_id"]),
                            kind=str(row.get("kind", "")),
                            data=cast(Mapping[str, Any], row.get("data") or {}),
                        )
                    )
        return found


@dataclass(frozen=True, slots=True)
class Played:
    """The outcome of replaying one transcript."""

    turn: Turn
    seen: tuple[SeenRecord, ...]
    observation: TurnObservation


def observe(turn: Turn, seen: Sequence[SeenRecord]) -> TurnObservation:
    """Reduce a finished turn to what the judge reads."""
    terminal = turn.terminal
    payload = terminal.payload
    reason: str | None = None
    status: Any
    if terminal.name == "done":
        status = "answered"
    elif terminal.name == "abstain" and isinstance(payload, AbstainEvent):
        status, reason = "abstain", payload.reason_code
    elif terminal.name == "denied" and isinstance(payload, DeniedEvent):
        status, reason = "denied", payload.reason_code
    elif terminal.name == "error" and isinstance(payload, ErrorEvent):
        status, reason = "error", payload.detail
    else:
        status = "error"
    citations = tuple(
        e.payload.record_id for e in turn.of("citation") if isinstance(e.payload, CitationEvent)
    )
    return TurnObservation(
        status=status,
        reason=reason,
        text=turn.text if status == "answered" else "",
        citation_ids=citations,
        returned_ids=frozenset(r.record_id for r in seen),
    )


def make_engine(world: GroundednessWorld, adapter: TranscriptAdapter) -> CopilotEngine:
    return CopilotEngine(
        adapter=adapter,
        ports=world.ports,
        settings=CopilotSettings(),
        clock=lambda: NOW,
        extra_ports=world.extra,
    )


async def play(
    world: GroundednessWorld,
    *,
    principal_name: str,
    question: str,
    rounds: Sequence[Sequence[Mapping[str, Any]]],
    answer: str | Callable[[Sequence[SeenRecord]], str],
) -> Played:
    """Run one transcript through the real engine as the named principal."""
    adapter = TranscriptAdapter(rounds=rounds, answer=answer)
    turn = await run_turn(make_engine(world, adapter), principal(principal_name), question)
    seen = tuple(adapter.seen())
    return Played(turn=turn, seen=seen, observation=observe(turn, seen))
