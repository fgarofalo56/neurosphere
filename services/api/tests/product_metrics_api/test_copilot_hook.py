"""The copilot usage hook (PRP-134 item 4): outcomes, one record per turn, never harmful."""

from __future__ import annotations

import time
from typing import Any

from action_plane_harness import ALICE, CAROL  # pyright: ignore[reportMissingImports]
from copilot_api_harness import (  # pyright: ignore[reportMissingImports]
    ScriptedAdapter,
    call,
    query_args,
    say,
)
from copilot_http_harness import make_http  # pyright: ignore[reportMissingImports]
from neurosphere_core.copilot.models import Completed
from neurosphere_core.errors import DependencyTransientError

FINANCE = "commercial:contoso:catalog:domain:finance"
CANARY = "canary-question-text-7f3a"


class RecordingSink:
    def __init__(self) -> None:
        self.started: list[tuple[str, str]] = []
        self.finished: list[tuple[str, str, str, int]] = []

    def record_turn_started(self, customer_id: str, principal_id: str) -> None:
        self.started.append((customer_id, principal_id))

    def record_turn_finished(
        self, customer_id: str, turn_id: str, outcome: str, latency_ms: int
    ) -> None:
        self.finished.append((customer_id, turn_id, outcome, latency_ms))


class ExplodingSink:
    def record_turn_started(self, customer_id: str, principal_id: str) -> None:
        time.sleep(0)  # a sink is called inline: it must be cheap, and here it fails
        raise RuntimeError(f"boom {principal_id}")

    def record_turn_finished(
        self, customer_id: str, turn_id: str, outcome: str, latency_ms: int
    ) -> None:
        raise RuntimeError("boom")


def _answering() -> ScriptedAdapter:
    return ScriptedAdapter(
        call("search_catalog", {"query": query_args("agent", domain=FINANCE)}),
        say("One agent is active [cite:r1]."),
    )


class _Failing(ScriptedAdapter):
    async def stream(self, request: Any):  # type: ignore[no-untyped-def]
        raise DependencyTransientError("down", reason="model_unavailable")
        yield Completed(stop_reason="end_turn")  # pragma: no cover


def _ask(http: Any, who: str = ALICE, text: str = "What changed?") -> list[tuple[str, Any]]:
    return http.ask(who, text)


def test_each_terminal_event_maps_to_one_outcome() -> None:
    cases = [
        (_answering(), "done"),
        (ScriptedAdapter(say("Spend doubled [cite:x].")), "abstain"),
        (ScriptedAdapter(call("delete_everything", {})), "denied"),
        (_Failing(say("x")), "error"),
    ]
    for model, expected in cases:
        http = make_http(model)
        sink = RecordingSink()
        http.api.h.app.state.copilot_usage_sink = sink
        events = _ask(http)
        assert events[-1][0] == expected
        assert len(sink.started) == 1 and len(sink.finished) == 1
        customer, _turn, outcome, latency = sink.finished[0]
        assert customer == "contoso" and outcome == expected and latency >= 0


def test_the_sink_never_sees_text_or_conversation_ids() -> None:
    http = make_http(_answering())
    sink = RecordingSink()
    http.api.h.app.state.copilot_usage_sink = sink
    created = http.create(ALICE)
    conversation_id = created.json()["id"]
    response = http.send(ALICE, conversation_id, CANARY)
    assert response.status_code == 200
    seen = repr((sink.started, sink.finished))
    assert CANARY not in seen and conversation_id not in seen
    assert "One agent is active" not in seen


def test_the_principal_is_the_pseudonymous_id_and_differs_per_user() -> None:
    http = make_http(_answering())
    sink = RecordingSink()
    http.api.h.app.state.copilot_usage_sink = sink
    _ask(http, ALICE)
    _ask(http, CAROL)
    assert sink.started[0][1] != sink.started[1][1]
    assert all("@" not in principal and ALICE not in principal for _, principal in sink.started)


def test_one_finish_record_per_turn_with_distinct_turn_ids() -> None:
    http = make_http(_answering())
    sink = RecordingSink()
    http.api.h.app.state.copilot_usage_sink = sink
    _ask(http)
    _ask(http)
    assert len(sink.finished) == 2
    assert sink.finished[0][1] != sink.finished[1][1]


def test_a_failing_sink_changes_nothing_about_the_response() -> None:
    plain = make_http(_answering())
    plain_events = _ask(plain)
    hooked = make_http(_answering())
    hooked.api.h.app.state.copilot_usage_sink = ExplodingSink()
    hooked_events = _ask(hooked)
    assert [n for n, _ in hooked_events] == [n for n, _ in plain_events]
    assert hooked_events[-1][0] == "done"


def test_a_slow_failing_sink_adds_no_measurable_delay_when_it_defers_its_work() -> None:
    """The contract is that a sink returns at once; a store-backed one schedules its write."""
    import asyncio

    from neurosphere_core.product_metrics import InMemoryUsageStore, StoreUsageSink

    store = InMemoryUsageStore()
    store.delay_seconds = 2.0
    store.fail = RuntimeError("down")
    sink = StoreUsageSink(store, write_timeout_seconds=0.05)
    http = make_http(_answering())
    http.api.h.app.state.copilot_usage_sink = sink
    began = time.perf_counter()
    events = _ask(http)
    elapsed = time.perf_counter() - began
    assert events[-1][0] == "done"
    assert elapsed < 1.5  # the 2 s store delay is never waited on
    assert asyncio.run(_drain(sink)) is None


async def _drain(sink: Any) -> None:
    await sink.drain()


def test_with_no_sink_behaviour_is_unchanged() -> None:
    http = make_http(_answering())
    assert getattr(http.api.h.app.state, "copilot_usage_sink", None) is None
    events = _ask(http)
    assert events[-1][0] == "done"


def test_a_non_sink_object_on_app_state_is_ignored() -> None:
    http = make_http(_answering())
    http.api.h.app.state.copilot_usage_sink = object()
    assert _ask(http)[-1][0] == "done"


def test_a_refused_request_records_nothing() -> None:
    http = make_http(_answering())
    sink = RecordingSink()
    http.api.h.app.state.copilot_usage_sink = sink
    response = http.send(ALICE, "no-such-conversation")
    assert response.status_code == 404
    assert sink.started == [] and sink.finished == []
