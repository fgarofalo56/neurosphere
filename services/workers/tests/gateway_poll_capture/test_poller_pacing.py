"""A capture tick of any size makes progress under the edge's per-producer rate limit.

Content posts are paced, stop at the first 429 and end at a per-tick deadline; telemetry posts wait
for ``Retry-After`` and retry a bounded number of times. Every wait goes through the rig's sleeper,
which moves the rig's monotonic clock: no test here sleeps.
"""

from __future__ import annotations

import logging
from collections import Counter
from typing import Any

import httpx
import pytest
from neurosphere_api.ingest.limits import TokenBucketLimiter
from neurosphere_connector_azure_monitor import GatewayContent
from neurosphere_workers.ingestion.gateway_poll import (
    STATUS_INGEST_FAILED,
    STATUS_OK,
    GatewayPollSettings,
)
from neurosphere_workers.ingestion.gateway_poll.poller import (
    RETRY_AFTER_MAX_SECONDS,
    TELEMETRY_RETRIES,
)

from .gateway_capture_support import (
    END,
    EVENTS,
    INTERACTIONS,
    SCOPE,
    START,
    content_rig,
    counts,
    exchange,
    gateway_row,
)


@pytest.fixture(autouse=True)
def _debug_logs(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)


def _ids(n: int) -> list[str]:
    return [f"corr-{i:03d}" for i in range(n)]


def _delivered(rig: Any) -> Counter[str]:
    """How often each event reached the edge, with content or without."""
    seen: Counter[str] = Counter()
    for batch in rig.edge.batch_ids:
        seen.update(batch)
    seen.update(body["event"]["id"] for body in rig.edge.bodies(INTERACTIONS))
    return seen


def test_pacing_settings_are_named_and_bounded() -> None:
    cfg = GatewayPollSettings()
    assert cfg.capture_posts_per_second == 10.0
    assert cfg.capture_tick_deadline_seconds == 120.0
    assert cfg.capture_post_timeout_seconds == 10.0
    assert cfg.capture_edge_margin_seconds == 60
    for field, bad in (
        ("capture_posts_per_second", 0),
        ("capture_posts_per_second", 21),
        ("capture_tick_deadline_seconds", 0),
        ("capture_tick_deadline_seconds", 901),
        ("capture_post_timeout_seconds", 31),
        ("capture_edge_margin_seconds", -1),
    ):
        with pytest.raises(ValueError):
            GatewayPollSettings.model_validate({field: bad})


async def test_300_exchanges_under_the_real_edge_bucket_deliver_once_and_advance(
    caplog: pytest.LogCaptureFixture,
) -> None:
    ids = _ids(300)
    rig, _ = content_rig(*(exchange(i) for i in ids))
    # The edge's own limiter at its defaults, on the clock the poller paces and sleeps on.
    rig.edge.limiter = TokenBucketLimiter(20.0, 40, clock=rig.monotonic)

    def after(route: str) -> None:
        rig.mono += 0.02  # every request takes 20 ms

    rig.edge.after = after
    stored = await rig.run()

    delivered = _delivered(rig)
    assert set(delivered) == {*ids, "corr-plain"}
    assert max(delivered.values()) == 1  # every event exactly once
    sent = [body["event"]["id"] for body in rig.edge.bodies(INTERACTIONS)]
    assert sorted(sent) == ids  # each exchange once through /interactions, all with content
    assert rig.edge.refused == []
    assert (stored.poll_status, stored.poll_watermark) == (STATUS_OK, END)
    seen = counts(caplog)
    assert (seen["content_posted"], seen["fallback"]) == (300, 0)
    assert rig.mono < GatewayPollSettings().capture_tick_deadline_seconds


async def test_a_429_in_the_middle_stops_content_for_the_rest_of_the_tick(
    caplog: pytest.LogCaptureFixture,
) -> None:
    ids = _ids(5)
    rig, _ = content_rig(*(exchange(i) for i in ids))
    rig.edge.script[INTERACTIONS] = [202, 202, 429]
    stored = await rig.run()
    assert rig.edge.routes == [SCOPE, EVENTS, *[INTERACTIONS] * 3, EVENTS]
    assert rig.edge.batch_ids == [["corr-plain"], ids[2:]]
    # The refused third post stored nothing: each event landed once, two of them with content.
    assert [b["event"]["id"] for b in rig.edge.bodies(INTERACTIONS)] == ids[:3]
    assert rig.edge.refused == [INTERACTIONS]
    assert (stored.poll_status, stored.poll_watermark) == (STATUS_OK, END)
    seen = counts(caplog)
    assert (seen["content_posted"], seen["fallback"]) == (2, 3)
    assert (seen["metadata_only_rate_limited"], seen["metadata_only_stopped"]) == (1, 2)
    assert seen["metadata_only_deadline"] == 0


async def test_content_posts_are_paced() -> None:
    rig, _ = content_rig(*(exchange(i) for i in _ids(4)), capture_posts_per_second=4.0)
    await rig.run()
    assert rig.sleeps == [0.25, 0.25, 0.25]


async def test_a_429_on_the_fallback_waits_and_then_succeeds(
    caplog: pytest.LogCaptureFixture,
) -> None:
    rig, _ = content_rig(exchange("corr-a"), exchange("corr-b"))
    rig.edge.retry_after = "3"
    rig.edge.script = {INTERACTIONS: [429], EVENTS: [202, 429, 202]}
    stored = await rig.run()
    assert rig.edge.routes == [SCOPE, EVENTS, INTERACTIONS, EVENTS, EVENTS]
    assert rig.edge.batch_ids == [["corr-plain"], ["corr-a", "corr-b"], ["corr-a", "corr-b"]]
    assert 3.0 in rig.sleeps
    assert (stored.poll_status, stored.poll_watermark) == (STATUS_OK, END)
    assert counts(caplog)["telemetry_retries"] == 1


async def test_a_429_on_the_first_batch_waits_and_then_sends_content() -> None:
    rig, _ = content_rig(exchange("corr-a"))
    rig.edge.script = {EVENTS: [429, 202]}
    stored = await rig.run()
    assert rig.edge.routes == [SCOPE, EVENTS, EVENTS, INTERACTIONS]
    assert rig.sleeps == [1.0]
    assert (stored.poll_status, stored.poll_watermark) == (STATUS_OK, END)


async def test_429_until_the_bound_is_used_up_holds_the_window() -> None:
    # Documented limit: the edge refusing telemetry past the retry bound holds the window, as any
    # other failed telemetry post does; the next tick polls it again.
    rig, _ = content_rig(exchange("corr-a"))
    rig.edge.retry_after = "3600"
    rig.edge.script = {EVENTS: [429] * (TELEMETRY_RETRIES + 1)}
    stored = await rig.run()
    assert rig.edge.routes == [SCOPE, *[EVENTS] * (TELEMETRY_RETRIES + 1)]
    assert rig.sleeps == [RETRY_AFTER_MAX_SECONDS] * TELEMETRY_RETRIES
    assert (stored.poll_status, stored.poll_watermark) == (STATUS_INGEST_FAILED, START)


async def test_an_unreadable_retry_after_waits_one_second() -> None:
    rig, _ = content_rig(exchange("corr-a"))
    rig.edge.retry_after = None
    rig.edge.script = {EVENTS: [429, 202]}
    await rig.run()
    assert rig.sleeps == [1.0]


async def test_the_deadline_sends_the_rest_without_content(
    caplog: pytest.LogCaptureFixture,
) -> None:
    ids = _ids(5)
    rig, _ = content_rig(
        *(exchange(i) for i in ids),
        capture_posts_per_second=2.0,
        capture_tick_deadline_seconds=1.0,
    )
    stored = await rig.run()
    assert [b["event"]["id"] for b in rig.edge.bodies(INTERACTIONS)] == ids[:2]
    assert rig.edge.batch_ids == [["corr-plain"], ids[2:]]
    assert (stored.poll_status, stored.poll_watermark) == (STATUS_OK, END)
    seen = counts(caplog)
    assert (seen["metadata_only_deadline"], seen["fallback"]) == (3, 3)


async def test_a_hanging_content_post_times_out_and_the_tick_goes_on(
    caplog: pytest.LogCaptureFixture,
) -> None:
    rig, _ = content_rig(exchange("corr-a"), exchange("corr-b"), capture_post_timeout_seconds=0.05)
    rig.edge.hang = [INTERACTIONS]
    stored = await rig.run()
    assert rig.edge.routes == [SCOPE, EVENTS, INTERACTIONS, INTERACTIONS, EVENTS]
    assert rig.edge.batch_ids == [["corr-plain"], ["corr-a"]]
    assert (stored.poll_status, stored.poll_watermark) == (STATUS_OK, END)
    seen = counts(caplog)
    assert (seen["content_post_ambiguous"], seen["content_posted"]) == (1, 1)


async def test_a_network_error_is_ambiguous_and_still_falls_back(
    caplog: pytest.LogCaptureFixture,
) -> None:
    rig, _ = content_rig(exchange("corr-a"), exchange("corr-b"))
    rig.edge.script[INTERACTIONS] = [httpx.ConnectError("gone")]
    stored = await rig.run()
    assert rig.edge.batch_ids == [["corr-plain"], ["corr-a"]]
    assert stored.poll_watermark == END
    seen = counts(caplog)
    assert (seen["content_post_ambiguous"], seen["content_posted"], seen["fallback"]) == (1, 1, 1)


async def test_switched_off_never_retries_or_waits() -> None:
    rig, _ = content_rig(exchange("corr-a"), capture_enabled=False)
    rig.edge.script = {EVENTS: [429, 202]}
    stored = await rig.run()
    assert rig.edge.routes == [EVENTS]
    assert rig.sleeps == []
    assert (stored.poll_status, stored.poll_watermark) == (STATUS_INGEST_FAILED, START)


# -- window edges ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("at", "near_edge"),
    [
        ("2026-10-29T10:00:30Z", True),  # 30 s after the window start
        ("2026-10-29T10:19:30Z", True),  # 30 s before the window end
        ("2026-10-29T10:05:00Z", False),
    ],
)
async def test_an_exchange_near_a_window_edge_is_sent_as_truncated(
    at: str, near_edge: bool, caplog: pytest.LogCaptureFixture
) -> None:
    # A chunk outside the window would be missing without a truncation flag; 600 plain characters
    # stand in for a message whose tail may be the front half of a credential.
    text = "a" * 600
    rig, _ = content_rig(GatewayContent("corr-a", prompt=text), records=[gateway_row("corr-a", at)])
    await rig.run()
    (body,) = rig.edge.bodies(INTERACTIONS)
    (part,) = body["content"]["parts"]
    assert part["truncated"] is near_edge
    assert len(part["text"]) == (600 - 512 if near_edge else 600)
    assert counts(caplog)["window_edge_truncated"] == int(near_edge)
