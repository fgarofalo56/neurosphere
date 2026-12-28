"""A rate-limited model is waited for, within a budget (issue 718)."""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
from copilot_api_harness import (  # pyright: ignore[reportMissingImports]
    FINANCE,
    ScriptedAdapter,
    Step,
    call,
    make_engine,
    make_scope,
    make_world,
    query_args,
    run_turn,
    say,
)
from neurosphere_api.copilot.models import ErrorEvent
from neurosphere_api.copilot.settings import CopilotSettings
from neurosphere_core.copilot.models import ModelEvent, ModelRequest
from neurosphere_core.errors import RateLimitedError
from neurosphere_core.scope import IdentityScope

SEARCH = call("search_catalog", {"query": query_args("agent", domain=FINANCE)})


def analyst() -> IdentityScope:
    return make_scope([("analyst", [FINANCE])], [FINANCE])


class ThrottledAdapter(ScriptedAdapter):
    """Refuses the numbered requests (0-based) with a 429, and replays the script otherwise."""

    def __init__(self, *steps: Step, refuse: set[int], retry_after: int = 5) -> None:
        super().__init__(*steps)
        self._refuse = refuse
        self._retry_after = retry_after
        self.attempts: list[ModelRequest] = []

    async def stream(self, request: ModelRequest) -> AsyncIterator[ModelEvent]:
        attempt = len(self.attempts)
        self.attempts.append(request)
        if attempt in self._refuse:
            raise RateLimitedError(self._retry_after, "slow down", reason="model_throttled")
        async for event in super().stream(request):
            yield event


class Sleeper:
    def __init__(self) -> None:
        self.waits: list[float] = []

    async def __call__(self, seconds: float) -> None:
        self.waits.append(seconds)


async def test_a_throttled_pass_waits_as_told_and_the_answer_arrives() -> None:
    model = ThrottledAdapter(SEARCH, say("One agent [cite:r1]."), refuse={1}, retry_after=7)
    sleeper = Sleeper()
    turn = await run_turn(make_engine(model, make_world(), sleep=sleeper), analyst())
    assert turn.terminal.name == "done"
    assert sleeper.waits == [7.0]
    assert model.attempts[1] == model.attempts[2], "the same request is sent again"
    assert [e.name for e in turn.events].count("tool") == 2, "the tool ran once"


async def test_the_wait_budget_is_shared_by_the_whole_turn() -> None:
    model = ThrottledAdapter(SEARCH, say("One [cite:r1]."), refuse={0, 2, 3}, retry_after=12)
    sleeper = Sleeper()
    turn = await run_turn(make_engine(model, make_world(), sleep=sleeper), analyst())
    payload = turn.terminal.payload
    assert isinstance(payload, ErrorEvent)
    assert (payload.code, payload.detail) == ("rate_limited", "model_throttled")
    assert sleeper.waits == [12.0, 12.0], "a third wait would pass 30 seconds"
    assert turn.persisted[0].status == "error"


async def test_a_wait_longer_than_the_budget_fails_at_once() -> None:
    model = ThrottledAdapter(say("x"), refuse={0}, retry_after=31)
    sleeper = Sleeper()
    turn = await run_turn(make_engine(model, make_world(), sleep=sleeper), analyst())
    assert turn.terminal.name == "error"
    assert sleeper.waits == [] and len(model.attempts) == 1


async def test_waiting_does_not_use_up_the_turn_deadline() -> None:
    settings = CopilotSettings(turn_timeout_seconds=0.5)
    model = ThrottledAdapter(SEARCH, say("One agent [cite:r1]."), refuse={0}, retry_after=1)
    turn = await run_turn(make_engine(model, make_world(), settings=settings), analyst())
    assert turn.terminal.name == "done"


def test_a_negative_wait_budget_is_refused() -> None:
    with pytest.raises(ValueError, match="max_throttle_wait_seconds"):
        CopilotSettings(max_throttle_wait_seconds=-1)
