"""Shared conformance checks for the portable ``ModelAdapter`` kinds (PRP-95 items 2 to 4).

Each check takes an ``AdapterHarness`` and raises ``AssertionError`` on a violation. A provider
is observed only through the request it was handed and the events or errors that came back.

Harness contract:
* ``adapter(scenario)``: an adapter replaying the recording of ``scenario``, plus the list its
  outbound requests are appended to (as decoded dictionaries).
* ``failing(status, retry_after)``: an adapter whose provider answers that HTTP status with a
  body containing ``LEAK``.
* ``garbled()``: an adapter whose provider ends a turn with an unknown finish reason.
* ``truncated()``: an adapter whose stream starts a tool call and ends with no finish reason.
* ``errored()``: an adapter whose stream starts a tool call and then reports an error whose
  text contains ``LEAK``.
* ``offered_tools(sent)``: the tool names a sent request offers the model.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from typing import Any, Final, Protocol

from neurosphere_core.copilot.models import (
    ActionSuggestion,
    Completed,
    ConversationTurn,
    ModelAdapter,
    ModelRequest,
    TextDelta,
    ToolCallRequested,
    collapse_text,
)
from neurosphere_core.copilot.models.recorded import load_conversation, scenarios
from neurosphere_core.errors import (
    DependencyTransientError,
    ForbiddenError,
    NeuroSphereError,
    RateLimitedError,
    UnauthorizedError,
)

LEAK: Final = "provider-body-canary"
PROMPT_CANARY: Final = "person.canary@example.com"


class AdapterHarness(Protocol):
    def adapter(self, scenario: str) -> tuple[ModelAdapter, list[dict[str, Any]]]: ...

    def failing(self, status: int, retry_after: str | None) -> ModelAdapter: ...

    def garbled(self) -> ModelAdapter: ...

    def truncated(self) -> ModelAdapter: ...

    def errored(self) -> ModelAdapter: ...

    def offered_tools(self, sent: dict[str, Any]) -> list[str]: ...


Check = Callable[[AdapterHarness], Awaitable[None]]


class _Capture(logging.Handler):
    def __init__(self) -> None:
        super().__init__(logging.DEBUG)
        self.lines: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(record.getMessage())


@contextmanager
def captured_logs() -> Iterator[list[str]]:
    root, handler = logging.getLogger(), _Capture()
    level = root.level
    root.addHandler(handler)
    root.setLevel(logging.DEBUG)
    try:
        yield handler.lines
    finally:
        root.removeHandler(handler)
        root.setLevel(level)


async def _collect(adapter: ModelAdapter, request: ModelRequest) -> list[Any]:
    return [event async for event in adapter.stream(request)]


async def normalizes_recorded_conversations(harness: AdapterHarness) -> None:
    for scenario in scenarios():
        adapter, _ = harness.adapter(scenario)
        recorded = load_conversation(scenario)
        events = await _collect(adapter, recorded.request)
        assert collapse_text(events) == collapse_text(list(recorded.events)), scenario
        assert sum(isinstance(e, Completed) for e in events) == 1, scenario
        assert isinstance(events[-1], Completed), scenario
        assert isinstance(events[0], TextDelta), scenario
        calls = [e for e in events if isinstance(e, ToolCallRequested | ActionSuggestion)]
        assert events[-1].stop_reason == ("tool_calls" if calls else "end_turn"), scenario


async def offers_only_the_server_tool_allowlist(harness: AdapterHarness) -> None:
    for scenario in scenarios():
        adapter, sent = harness.adapter(scenario)
        request = load_conversation(scenario).request
        await _collect(adapter, request)
        assert len(sent) == 1, scenario
        assert harness.offered_tools(sent[0]) == [t.name for t in request.tools], scenario


async def redacts_before_the_request_leaves(harness: AdapterHarness) -> None:
    adapter, sent = harness.adapter("text_answer")
    request = load_conversation("text_answer").request
    turn = ConversationTurn(role="user", content=f"mail {PROMPT_CANARY} about it")
    await _collect(adapter, request.model_copy(update={"turns": (turn,)}))
    assert PROMPT_CANARY not in json.dumps(sent[0])


async def maps_failures_to_the_taxonomy_without_bodies(harness: AdapterHarness) -> None:
    cases: tuple[tuple[int, str | None, type[NeuroSphereError]], ...] = (
        (401, None, UnauthorizedError),
        (403, None, ForbiddenError),
        (429, "7", RateLimitedError),
        (429, None, RateLimitedError),
        (500, None, DependencyTransientError),
        (503, None, DependencyTransientError),
    )
    request = load_conversation("text_answer").request
    for status, retry_after, expected in cases:
        with captured_logs() as lines:
            try:
                await _collect(harness.failing(status, retry_after), request)
            except NeuroSphereError as exc:
                error = exc
            else:
                raise AssertionError(f"HTTP {status} did not raise")
        assert type(error) is expected, (status, type(error).__name__)
        text = " ".join([str(error), *lines])
        assert LEAK not in text, status
        assert request.turns[0].content not in text, status
        if isinstance(error, RateLimitedError):
            assert error.retry_after_seconds == (int(retry_after) if retry_after else 5)


async def refuses_an_invalid_response(harness: AdapterHarness) -> None:
    try:
        await _collect(harness.garbled(), load_conversation("text_answer").request)
    except DependencyTransientError as exc:
        assert exc.status == 502
    else:
        raise AssertionError("an unknown finish reason was accepted")


async def _refuses_without_completing(adapter: ModelAdapter) -> None:
    events: list[Any] = []
    try:
        async for event in adapter.stream(load_conversation("tool_call").request):
            events.append(event)
    except DependencyTransientError as exc:
        assert LEAK not in str(exc)
    else:
        raise AssertionError("a failed stream was reported as a finished turn")
    assert not [e for e in events if not isinstance(e, TextDelta)], events


async def refuses_a_truncated_stream_after_a_tool_call(harness: AdapterHarness) -> None:
    await _refuses_without_completing(harness.truncated())


async def refuses_an_error_inside_the_stream(harness: AdapterHarness) -> None:
    await _refuses_without_completing(harness.errored())


CHECKS: Final[dict[str, Check]] = {
    check.__name__: check
    for check in (
        normalizes_recorded_conversations,
        offers_only_the_server_tool_allowlist,
        redacts_before_the_request_leaves,
        maps_failures_to_the_taxonomy_without_bodies,
        refuses_an_invalid_response,
        refuses_a_truncated_stream_after_a_tool_call,
        refuses_an_error_inside_the_stream,
    )
}
