"""Shared conformance checks for a network ``SiemSink`` (PRP-92 item 4).

Each check takes a fresh ``SiemHarness`` and raises ``AssertionError`` on a violation. A sink is
observed only through the record bodies its destination holds.

Harness contract:
* ``new_sink()``: a sink writing to this harness's destination, which starts empty.
* ``new_unreachable_sink()``: a sink of the same kind whose destination cannot take an event.
* ``received(count)``: the bodies at the destination, in order, once at least ``count`` are there.
  It returns everything there is, so a surplus record shows.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from typing import Any, Protocol

from neurosphere_core.audit.siem import SiemExporter, SiemSink
from neurosphere_core.audit.siem_health import SiemSinkHealth

#: Longest an ``emit`` to an unreachable destination may take to raise.
RAISE_WITHIN = 10.0


class SiemHarness(Protocol):
    def new_sink(self) -> SiemSink: ...

    def new_unreachable_sink(self) -> SiemSink: ...

    async def received(self, count: int) -> list[bytes]: ...


Check = Callable[[SiemHarness], Awaitable[None]]


def _canonical(event: Any) -> bytes:
    return json.dumps(event, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


async def check_one_record_per_event(h: SiemHarness) -> None:
    sink = h.new_sink()
    events = [{"event_type": "conformance", "number": n} for n in range(3)]
    for event in events:
        await sink.emit(event)
    bodies = await h.received(len(events))
    assert [json.loads(b) for b in bodies] == events, "expected one record per event, in order"


async def check_body_is_stable_sorted_ascii_json(h: SiemHarness) -> None:
    sink = h.new_sink()
    # Keys out of order at both levels, and text outside ASCII.
    event = {"zulu": "caf\u00e9 \u2603", "alpha": {"two": 2, "one": 1}}
    same = {"alpha": {"one": 1, "two": 2}, "zulu": "caf\u00e9 \u2603"}
    await sink.emit(event)
    await sink.emit(same)
    first, second = await h.received(2)
    assert first.isascii(), "the body must be ASCII"
    assert first == second == _canonical(event), "equal events must give the same sorted body"


async def check_redacted_fields_stay_redacted(h: SiemHarness) -> None:
    """What ``SiemExporter`` redacted must not come back out of the sink."""
    person = "a.person" + "@" + "example.com"
    canary = "abcdef0123456789" * 2
    bearer = "Bearer " + canary
    pointer = "snapshots/private/pointer-1"
    exporter = SiemExporter([h.new_sink()])
    await exporter.export_signal(
        "conformance.signal",
        {
            "actor": person,
            "authorization": bearer,
            "snapshot_ref": pointer,
            "note": "kept-text",
        },
    )
    assert exporter.failures == 0, "the sink refused a redacted event"
    (body,) = await h.received(1)
    for secret in (person, canary, pointer):
        assert secret.encode() not in body, "a redacted value reached the SIEM"
    signal = json.loads(body)["signal"]
    assert signal["note"] == "kept-text"
    assert set(signal) == {"actor", "authorization", "snapshot_ref", "note"}


async def check_unreachable_destination_raises(h: SiemHarness) -> None:
    sink = h.new_unreachable_sink()
    raised: Exception | None = None
    bound = asyncio.timeout(RAISE_WITHIN)
    try:
        async with bound:
            await sink.emit({"event_type": "conformance"})
    except Exception as exc:
        assert not bound.expired(), "emit did not give up within the bound"
        raised = exc
    assert raised is not None, "emit to an unreachable destination must raise"


async def check_exporter_isolates_a_failing_sink(h: SiemHarness) -> None:
    health = SiemSinkHealth("conformance")
    exporter = SiemExporter([h.new_unreachable_sink(), h.new_sink()], health=health)
    async with asyncio.timeout(RAISE_WITHIN):
        await exporter.export_signal("conformance.signal", {"note": "one"})
    (body,) = await h.received(1)
    assert json.loads(body)["signal"] == {"note": "one"}, "the healthy sink must still get it"
    assert exporter.failures == 1, "the failing sink was not counted"
    seen = health.snapshot()
    assert (seen.total_failures, seen.total_sent) == (1, 1)
    assert seen.last_failure_reason in {"sink_timeout", "sink_unavailable", "sink_error"}


CHECKS: dict[str, Check] = {
    "one_record_per_event": check_one_record_per_event,
    "body_is_stable_sorted_ascii_json": check_body_is_stable_sorted_ascii_json,
    "redacted_fields_stay_redacted": check_redacted_fields_stay_redacted,
    "unreachable_destination_raises": check_unreachable_destination_raises,
    "exporter_isolates_a_failing_sink": check_exporter_isolates_a_failing_sink,
}
