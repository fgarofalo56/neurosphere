"""Content the edge accepted is never posted again when a held window is re-read.

The poller remembers, per gateway, the ids of events whose content post the edge accepted (or may
have accepted: a timeout or network error). A re-read of a held window sends those events as
telemetry without content. The memory holds ids only, is bounded, and forgets a gateway's entries
once its watermark has passed them.
"""

from __future__ import annotations

import logging
from collections import Counter
from datetime import timedelta
from typing import Any

import pytest
from neurosphere_core.gateway import GatewayRegistration
from neurosphere_workers.ingestion.gateway_poll import STATUS_INGEST_FAILED, STATUS_OK, poller
from neurosphere_workers.ingestion.gateway_poll.poller import (
    ACCEPTED_CONTENT_CAP,
    TELEMETRY_RETRIES,
    AcceptedContent,
)

from .gateway_capture_support import (
    CUSTOMER,
    DOMAIN,
    END,
    EVENTS,
    INTERACTIONS,
    START,
    CaptureRig,
    content_rig,
    counts,
    exchange,
    gateway_row,
)


@pytest.fixture(autouse=True)
def _debug_logs(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)


async def _tick_again(rig: CaptureRig, gateway_id: str) -> GatewayRegistration:
    rig.connector.closed = 0  # the rig hands out one connector; each tick closes it once
    await rig.poller.tick()
    stored = await rig.store.get(CUSTOMER, DOMAIN, gateway_id)
    assert stored is not None
    return stored


def _accepted_content_posts(rig: CaptureRig) -> Counter[str]:
    """Content posts the edge stored, by event id: each one is a stored interaction."""
    return Counter(
        body["event"]["id"]
        for route, body, status in rig.edge.answered
        if route == INTERACTIONS and status == 202
    )


def _accepted_telemetry(rig: CaptureRig) -> Counter[str]:
    """Every accepted delivery of an event, with content or without."""
    seen: Counter[str] = Counter()
    for route, body, status in rig.edge.answered:
        if status != 202:
            continue
        if route == EVENTS:
            seen.update(event["id"] for event in body)
        elif route == INTERACTIONS:
            seen[body["event"]["id"]] += 1
    return seen


def _content_ids(rig: CaptureRig) -> list[str]:
    return [body["event"]["id"] for body in rig.edge.bodies(INTERACTIONS)]


@pytest.mark.parametrize(
    "fallback_failure", [[429] * (TELEMETRY_RETRIES + 1), [503]], ids=["429-bound", "5xx"]
)
async def test_accepted_content_is_not_posted_again_when_the_window_is_held(
    fallback_failure: list[int | Exception], caplog: pytest.LogCaptureFixture
) -> None:
    rows = [gateway_row("corr-a"), gateway_row("corr-b")]
    rig, _ = content_rig(exchange("corr-a"), exchange("corr-b"), records=rows)
    # corr-a's content is accepted, corr-b's refused; corr-b's metadata-only fallback then fails.
    rig.edge.script = {INTERACTIONS: [202, 500], EVENTS: list(fallback_failure)}
    first = await rig.run()
    assert (first.poll_status, first.poll_watermark) == (STATUS_INGEST_FAILED, START)
    assert _content_ids(rig) == ["corr-a", "corr-b"]

    caplog.clear()
    second = await _tick_again(rig, first.id)  # the edge is healthy now

    assert (second.poll_status, second.poll_watermark) == (STATUS_OK, END)
    # No second /interactions post for corr-a; corr-b's content goes now.
    assert _content_ids(rig) == ["corr-a", "corr-b", "corr-b"]
    assert _accepted_content_posts(rig) == Counter({"corr-a": 1, "corr-b": 1})
    # corr-a is still delivered as telemetry on the re-read, without content: the pipeline dedupes
    # it on its event id against the copy /interactions stored, so each event is stored once.
    replayed = rig.edge.bodies(EVENTS)[-1]
    assert [event["id"] for event in replayed] == ["corr-a"]
    assert "content" not in replayed[0]
    assert set(_accepted_telemetry(rig)) == {"corr-a", "corr-b"}
    seen = counts(caplog)
    assert (seen["content_already_accepted"], seen["content_posted"]) == (1, 1)


async def test_a_timed_out_content_post_is_not_posted_again(
    caplog: pytest.LogCaptureFixture,
) -> None:
    rig, _ = content_rig(
        exchange("corr-a"), records=[gateway_row("corr-a")], capture_post_timeout_seconds=0.05
    )
    rig.edge.hang = [INTERACTIONS]  # the edge may or may not have stored it
    rig.edge.script = {EVENTS: [503]}  # and the metadata-only fallback fails: the window is held
    first = await rig.run()
    assert (first.poll_status, first.poll_watermark) == (STATUS_INGEST_FAILED, START)

    caplog.clear()
    second = await _tick_again(rig, first.id)

    assert (second.poll_status, second.poll_watermark) == (STATUS_OK, END)
    assert _content_ids(rig) == ["corr-a"]  # the ambiguous post only, never a second one
    assert rig.edge.batch_ids[-1] == ["corr-a"]
    assert counts(caplog)["content_already_accepted"] == 1


async def test_an_envelope_failure_after_an_acceptance_does_not_repost_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rows = [gateway_row("corr-a"), gateway_row("corr-b")]
    rig, _ = content_rig(exchange("corr-a"), exchange("corr-b"), records=rows)
    real = poller.content_envelope
    built: list[str] = []

    def flaky(data: Any, item: Any, authorization: Any) -> Any:
        built.append(item.correlation_id)
        if len(built) == 2:
            raise RuntimeError("envelope")
        return real(data, item, authorization)

    monkeypatch.setattr(poller, "content_envelope", flaky)
    first = await rig.run()
    assert first.poll_watermark == START  # the poll failed: the window is held
    assert first.poll_status is not None
    assert first.poll_status.startswith("poll_failed")
    assert _content_ids(rig) == ["corr-a"]

    second = await _tick_again(rig, first.id)

    assert (second.poll_status, second.poll_watermark) == (STATUS_OK, END)
    assert _content_ids(rig) == ["corr-a", "corr-b"]


async def test_entries_are_dropped_once_the_watermark_passes_them() -> None:
    rows = [gateway_row("corr-a"), gateway_row("corr-b")]
    rig, _ = content_rig(exchange("corr-a"), exchange("corr-b"), records=rows)
    rig.edge.script = {INTERACTIONS: [202, 500], EVENTS: [503]}
    first = await rig.run()
    assert len(rig.poller.accepted_content) == 1
    assert rig.poller.accepted_content.has(first.id, "corr-a")

    second = await _tick_again(rig, first.id)

    assert second.poll_watermark == END
    assert len(rig.poller.accepted_content) == 0


def test_forget_before_keeps_later_entries_and_other_gateways() -> None:
    memory = AcceptedContent()
    memory.add("gw-1", "early", START)
    memory.add("gw-1", "late", END)
    memory.add("gw-1", "untimed", None)
    memory.add("gw-2", "other", START)
    memory.forget_before("gw-1", START + timedelta(minutes=1))
    assert not memory.has("gw-1", "early")
    assert memory.has("gw-1", "late")
    assert memory.has("gw-1", "untimed")  # no readable time: kept until the cap evicts it
    assert memory.has("gw-2", "other")


def test_the_cap_evicts_the_oldest_entries() -> None:
    assert ACCEPTED_CONTENT_CAP == 50_000
    memory = AcceptedContent(cap=3)
    for n in range(5):
        memory.add("gw-1", f"e{n}", START)
    assert len(memory) == 3
    assert [memory.has("gw-1", f"e{n}") for n in range(5)] == [False, False, True, True, True]


async def test_switched_off_keeps_no_state() -> None:
    rig, _ = content_rig(exchange("corr-a"), capture_enabled=False)
    rig.edge.script = {EVENTS: [503]}
    first = await rig.run()
    second = await _tick_again(rig, first.id)
    assert second.poll_watermark == END
    assert INTERACTIONS not in rig.edge.routes
    assert len(rig.poller.accepted_content) == 0
