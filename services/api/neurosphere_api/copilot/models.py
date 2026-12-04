"""Wire models of the copilot API (PRP-19 wire contract, decided 2026-10-21).

Requests: ``MessageBody`` (text plus a context hint). Responses: the conversation views and the
SSE event payloads. Every model forbids extra members. Event payloads are the exact shapes the
chat UI (item 6) and the mock API (item 7) code against.
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

__all__ = [
    "AbstainEvent",
    "ActionSuggestionEvent",
    "ChartEvent",
    "CitationEvent",
    "ContextEvent",
    "ConversationCreated",
    "ConversationList",
    "ConversationSummary",
    "ConversationView",
    "CopilotStatus",
    "DeniedEvent",
    "DoneEvent",
    "ErrorEvent",
    "MessageBody",
    "MessageContext",
    "SseEvent",
    "TimeRange",
    "TokenEvent",
    "ToolEvent",
    "TurnView",
]

ShortText = Annotated[str, StringConstraints(max_length=128)]
FilterValue = ShortText | Annotated[list[ShortText], Field(max_length=10)]
EntityId = Annotated[str, StringConstraints(min_length=1, max_length=512)]
Freshness = Literal["fresh", "stale", "unknown"]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _parse(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


class TimeRange(_Model):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    from_: Annotated[str, Field(alias="from", max_length=40)]
    to: Annotated[str, Field(max_length=40)]

    @model_validator(mode="after")
    def _ordered(self) -> TimeRange:
        try:
            start, end = _parse(self.from_), _parse(self.to)
        except ValueError:
            raise ValueError("time_range bounds must be ISO 8601 timestamps") from None
        if start.tzinfo is None or end.tzinfo is None or start > end:
            raise ValueError("time_range must be an ordered, timezone-aware interval")
        return self


class MessageContext(_Model):
    """What the UI shows the user right now. A hint that can only narrow the derived scope."""

    page: ShortText | None = None
    route: Annotated[str | None, StringConstraints(max_length=256)] = None
    filters: dict[ShortText, FilterValue] = Field(default_factory=dict[str, FilterValue])
    time_range: TimeRange | None = None
    selection: Annotated[list[EntityId], Field(max_length=100)] = Field(default_factory=list[str])
    domain_id: Annotated[str | None, StringConstraints(max_length=512)] = None

    @field_validator("filters")
    @classmethod
    def _bounded(cls, value: dict[str, FilterValue]) -> dict[str, FilterValue]:
        if len(value) > 16:
            raise ValueError("too many filters")
        return value


class MessageBody(_Model):
    text: Annotated[str, StringConstraints(min_length=1, max_length=8000)]
    context: MessageContext = Field(default_factory=MessageContext)


# -- conversation views -------------------------------------------------------------------------


class ConversationCreated(_Model):
    id: str
    created_at: str
    retention_class: str
    expires_at: str


class CitationView(_Model):
    record_id: str
    kind: str
    source: str
    as_of: str | None
    freshness: Freshness
    url: str | None = None
    """Docs page link, only for kind ``document``. Omitted from the SSE wire when absent."""
    window_start: str | None = None
    """Start of the summarised window, only for kind ``telemetry_summary``."""
    window_end: str | None = None
    """End of the summarised window, only for kind ``telemetry_summary``."""

    def stored(self) -> dict[str, object]:
        """The persisted dict: the optional link fields are left out when absent."""
        return self.model_dump(exclude=_absent_link_fields(self))


_LINK_FIELDS = ("url", "window_start", "window_end")


def _absent_link_fields(view: CitationView) -> set[str]:
    return {name for name in _LINK_FIELDS if getattr(view, name) is None}


class TurnView(_Model):
    message_id: str
    role: Literal["user", "assistant"]
    text: str
    status: Literal["answered", "abstain", "denied", "error"] | None
    reason_code: str | None
    citations: list[CitationView]
    created_at: str
    retention_class: str
    expires_at: str


class ConversationSummary(_Model):
    id: str
    created_at: str
    updated_at: str
    retention_class: str
    expires_at: str


class ConversationView(ConversationSummary):
    turns: list[TurnView]


class ConversationList(_Model):
    items: list[ConversationSummary]
    next_cursor: str | None


# -- SSE event payloads -------------------------------------------------------------------------


class ContextEvent(_Model):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    page: str | None
    route: str | None
    filters: dict[str, FilterValue]
    time_range: TimeRange | None
    selection: list[str]
    dropped_selection_count: int
    applied_domains: list[str]


class ToolEvent(_Model):
    name: str
    status: Literal["started", "ok", "refused"]


class ProgressEvent(_Model):
    """Where the turn is: a model pass, a tool phase or the answer check. No content."""

    phase: Literal["model", "tools", "checking"]
    iteration: int


class TokenEvent(_Model):
    text: str


class CitationEvent(CitationView):
    pass


class ChartEvent(_Model):
    chart_plan: dict[str, object]
    query_spec: dict[str, object] | None = None
    """The exact ``StructuredQuery`` of the one tool call that supplied the chart's rows, only
    when it is report-runnable. Set by the server from its own record of tool calls; never by the
    model. Omitted from the wire when absent."""


class CopilotStatus(_Model):
    """``GET /api/v1/copilot/status``: the copilot component state, never any configuration."""

    state: Literal["ready", "disabled", "failed"]
    reason_code: str | None = None
    synthetic: bool = False
    """True when the composed adapter replays recordings and never reaches a model."""


class ActionSuggestionEvent(_Model):
    intent_id: str
    domain_id: str
    action_type: str
    target: dict[str, object]
    intent_hash: str


class DoneEvent(_Model):
    message_id: str
    status: Literal["answered"] = "answered"


class AbstainEvent(_Model):
    message_id: str
    reason_code: str
    reason: str


class DeniedEvent(_Model):
    message_id: str
    reason_code: str
    reason: str


class ErrorEvent(_Model):
    code: str
    detail: str


EventPayload = (
    ContextEvent
    | ToolEvent
    | ProgressEvent
    | TokenEvent
    | CitationEvent
    | ChartEvent
    | ActionSuggestionEvent
    | DoneEvent
    | AbstainEvent
    | DeniedEvent
    | ErrorEvent
)

TERMINAL_EVENTS = frozenset({"done", "abstain", "denied", "error"})


class SseEvent(BaseModel):
    """One server-sent event: the ``event:`` name and its typed payload."""

    model_config = ConfigDict(frozen=True)

    name: Literal[
        "context",
        "progress",
        "tool",
        "token",
        "citation",
        "chart",
        "action_suggestion",
        "done",
        "abstain",
        "denied",
        "error",
    ]
    payload: EventPayload

    def encode(self) -> bytes:
        exclude: set[str] | None = None
        if isinstance(self.payload, ChartEvent) and self.payload.query_spec is None:
            exclude = {"query_spec"}
        elif isinstance(self.payload, CitationView):
            exclude = _absent_link_fields(self.payload)
        data = json.dumps(
            self.payload.model_dump(mode="json", by_alias=True, exclude=exclude),
            separators=(",", ":"),
            ensure_ascii=False,
        )
        return f"event: {self.name}\ndata: {data}\n\n".encode()

    @property
    def terminal(self) -> bool:
        return self.name in TERMINAL_EVENTS
