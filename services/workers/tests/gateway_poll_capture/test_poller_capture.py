"""When the gateway poller captures message content, what it sends, and in which order."""

from __future__ import annotations

import hashlib
import logging
from datetime import timedelta
from typing import Any

import httpx
import pytest
from neurosphere_connector_azure_monitor import GatewayContent, GatewayContentResult
from neurosphere_contracts.telemetry.v1.content_envelope import ContentEnvelope
from neurosphere_core.errors import DependencyTransientError, ForbiddenError, RateLimitedError
from neurosphere_workers.ingestion.gateway_poll import (
    STATUS_INGEST_FAILED,
    STATUS_OK,
    STATUS_REFUSED_GOVERNMENT,
    GatewayPollSettings,
)
from neurosphere_workers.ingestion.gateway_poll.capture import trace_id_for

from .gateway_capture_support import (
    ALLOWED,
    DENIED,
    DOMAIN,
    END,
    EVENTS,
    GUID,
    INTERACTIONS,
    SCOPE,
    SOURCE,
    START,
    CaptureRig,
    ContentConnector,
    PollOnlyConnector,
    content_rig,
    counts,
    exchange,
    gateway_row,
    mcp_row,
    poll_result,
)


@pytest.fixture(autouse=True)
def _debug_logs(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)


def _parts(body: dict[str, Any]) -> dict[str, str]:
    return {part["part"]: part["text"] for part in body["content"]["parts"]}


# -- switch and scope --------------------------------------------------------------------------


def test_the_switch_is_off_by_default_and_read_from_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("NS_GATEWAY_POLL_CAPTURE_ENABLED", raising=False)
    assert GatewayPollSettings().capture_enabled is False
    monkeypatch.setenv("NS_GATEWAY_POLL_CAPTURE_ENABLED", "true")
    assert GatewayPollSettings().capture_enabled is True


async def test_switched_off_asks_and_reads_nothing(caplog: pytest.LogCaptureFixture) -> None:
    rig, connector = content_rig(exchange(), capture_enabled=False)
    stored = await rig.run()
    assert connector.queries == []
    assert rig.edge.routes == [EVENTS]
    assert rig.edge.batch_ids == [[GUID, "corr-plain"]]
    assert (stored.poll_status, stored.poll_watermark) == (STATUS_OK, END)
    assert not [r for r in caplog.records if "capture" in str(getattr(r, "event", ""))]


@pytest.mark.parametrize(
    ("answer", "status", "counter"),
    [
        (DENIED, 200, "scope_denied"),
        ({**ALLOWED, "parts": ["tool_input"]}, 200, "scope_denied"),
        (ALLOWED, 503, "scope_failed"),
        (b"not json", 200, "scope_failed"),
        ([ALLOWED], 200, "scope_failed"),
        ({}, 200, "scope_failed"),
        ({**ALLOWED, "allowed": "true"}, 200, "scope_failed"),
        ({**ALLOWED, "parts": None}, 200, "scope_failed"),
        ({**ALLOWED, "max_part_chars": 0}, 200, "scope_failed"),
        ({**ALLOWED, "capture_policy_version": None}, 200, "scope_failed"),
        ({**ALLOWED, "cache_ttl_seconds": None}, 200, "scope_failed"),
        ({**ALLOWED, "cache_ttl_seconds": 10**30}, 200, "scope_failed"),
    ],
)
async def test_no_valid_yes_means_the_same_posts_as_switched_off(
    answer: Any, status: int, counter: str, caplog: pytest.LogCaptureFixture
) -> None:
    off, _ = content_rig(exchange(), capture_enabled=False)
    await off.run()
    rig, connector = content_rig(exchange())
    rig.edge.scope, rig.edge.scope_status = answer, status
    stored = await rig.run()
    assert connector.queries == []
    assert rig.edge.routes == [SCOPE, EVENTS]
    assert rig.edge.raw[1:] == off.edge.raw
    assert (stored.poll_status, stored.poll_watermark) == (STATUS_OK, END)
    assert counts(caplog)[counter] == 1


async def test_one_scope_request_and_one_query_for_exactly_the_polled_window() -> None:
    rig, connector = content_rig(exchange())
    await rig.run()
    assert rig.edge.bodies(SCOPE) == [{"domain_id": DOMAIN, "source_id": SOURCE}]
    assert connector.windows == [(START, END)]
    assert connector.closed == 1


async def test_nothing_is_read_for_an_empty_window_or_without_gateway_rows() -> None:
    for polled in (
        poll_result([gateway_row(GUID)], end=START),
        poll_result([]),
        poll_result([mcp_row(GUID)]),
    ):
        connector = ContentConnector(polled, GatewayContentResult(items=(exchange(),)))
        rig = CaptureRig(connector)
        await rig.run()
        assert connector.queries == []
        assert SCOPE not in rig.edge.routes
        assert INTERACTIONS not in rig.edge.routes


async def test_a_connector_without_content_support_is_only_polled() -> None:
    rig = CaptureRig(PollOnlyConnector(poll_result([gateway_row(GUID)])))
    stored = await rig.run()
    assert rig.edge.routes == [EVENTS]
    assert stored.poll_status == STATUS_OK


# -- pairing and posting -----------------------------------------------------------------------


async def test_batch_first_then_each_content_event_once(caplog: pytest.LogCaptureFixture) -> None:
    rows = [gateway_row("corr-a"), mcp_row("corr-a"), gateway_row("corr-b"), gateway_row(GUID)]
    rig, _ = content_rig(exchange(GUID), exchange("corr-a"), exchange("corr-gone"), records=rows)
    stored = await rig.run()
    assert rig.edge.routes == [SCOPE, EVENTS, INTERACTIONS, INTERACTIONS]
    assert rig.edge.batch_ids == [["corr-a:mcp", "corr-b"]]
    assert [b["event"]["id"] for b in rig.edge.bodies(INTERACTIONS)] == ["corr-a", GUID]
    assert (stored.poll_status, stored.poll_watermark) == (STATUS_OK, END)
    seen = counts(caplog)
    assert (seen["content_read"], seen["content_posted"], seen["captured"]) == (3, 2, 2)
    assert seen["fallback"] == 0


async def test_the_event_is_the_one_the_batch_would_have_carried() -> None:
    off, _ = content_rig(exchange(), capture_enabled=False)
    await off.run()
    rig, _ = content_rig(exchange())
    await rig.run()
    (body,) = rig.edge.bodies(INTERACTIONS)
    assert body["event"] == off.edge.bodies(EVENTS)[0][0]


async def test_the_envelope_is_a_valid_contract_document() -> None:
    rig, _ = content_rig(exchange())
    await rig.run()
    (body,) = rig.edge.bodies(INTERACTIONS)
    assert body.keys() == {"event", "content"}
    envelope = ContentEnvelope.model_validate(body["content"])
    data = body["event"]["data"]
    assert envelope.event_id.root == data["event_id"] == GUID
    assert envelope.source_id.root == SOURCE
    assert envelope.cloud == "commercial"
    assert envelope.occurred_at.root == data["event_time"]
    assert envelope.trace_id.root == GUID.replace("-", "")
    assert "span_id" not in body["content"]
    assert _parts(body) == {"prompt": "hello", "response": "world"}
    assert [part.truncated for part in envelope.parts] == [False, False]


def test_trace_id_is_the_guid_or_a_digest_and_never_zero() -> None:
    assert trace_id_for(GUID.upper()) == GUID.replace("-", "")
    for other in ("corr-1", "00000000-0000-0000-0000-000000000000"):
        assert trace_id_for(other) == hashlib.sha256(other.encode()).hexdigest()[:32]


@pytest.mark.parametrize(
    ("part", "column", "forbidden"),
    [
        ("prompt", "RequestMessages", "ResponseMessages"),
        ("response", "ResponseMessages", "RequestMessages"),
    ],
)
async def test_only_authorised_columns_and_parts(part: str, column: str, forbidden: str) -> None:
    rig, connector = content_rig(exchange())  # the fake returns both parts whatever was asked
    rig.edge.scope = {**ALLOWED, "parts": [part, "system_instructions"]}
    await rig.run()
    (query,) = connector.queries
    assert column in query
    assert forbidden not in query
    assert list(_parts(rig.edge.bodies(INTERACTIONS)[0])) == [part]


async def test_duplicate_rows_of_one_exchange_do_not_compete_with_its_content() -> None:
    # A long message has several LLM log rows, so the joined gateway query repeats the request.
    # A copy without content in the batch would arrive first and win the pipeline's dedupe.
    rows = [gateway_row(GUID), gateway_row("corr-plain"), gateway_row(GUID)]
    rig, _ = content_rig(exchange(), records=rows)
    await rig.run()
    assert rig.edge.batch_ids == [["corr-plain"]]
    assert len(rig.edge.bodies(INTERACTIONS)) == 1


@pytest.mark.parametrize("word", ["skipped_no_policy", "dropped", "shed", "failed"])
async def test_an_accepted_post_is_done_whatever_capture_says(
    word: str, caplog: pytest.LogCaptureFixture
) -> None:
    rig, _ = content_rig(exchange())
    rig.edge.capture = word
    await rig.run()
    assert rig.edge.routes == [SCOPE, EVENTS, INTERACTIONS]
    seen = counts(caplog)
    assert (seen["content_posted"], seen["captured"], seen["fallback"]) == (1, 0, 0)


async def test_text_that_is_blank_sends_the_event_plain() -> None:
    rig, _ = content_rig(GatewayContent(GUID, prompt=" \x00\n"))
    await rig.run()
    assert rig.edge.batch_ids == [["corr-plain"], [GUID]]
    assert INTERACTIONS not in rig.edge.routes


# -- failures ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "error",
    [
        ForbiddenError("denied"),
        RateLimitedError(5, "slow"),
        DependencyTransientError("down"),
        KeyError("unexpected"),
    ],
)
async def test_a_failed_content_read_costs_only_content(
    error: Exception, caplog: pytest.LogCaptureFixture
) -> None:
    connector = ContentConnector(poll_result([gateway_row(GUID)]), error)
    rig = CaptureRig(connector)
    stored = await rig.run()
    assert len(connector.queries) == 1
    assert rig.edge.routes == [SCOPE, EVENTS]
    assert rig.edge.batch_ids == [[GUID]]
    assert (stored.poll_status, stored.poll_watermark) == (STATUS_OK, END)
    assert counts(caplog)["content_read_failed"] == 1


async def test_a_partial_content_read_sends_what_was_read(caplog: pytest.LogCaptureFixture) -> None:
    connector = ContentConnector(
        poll_result([gateway_row(GUID), gateway_row("corr-lost")]),
        GatewayContentResult(items=(exchange(),), partial=True, omitted_correlations=1),
    )
    rig = CaptureRig(connector)
    stored = await rig.run()
    assert rig.edge.batch_ids == [["corr-lost"]]
    assert len(rig.edge.bodies(INTERACTIONS)) == 1
    assert (stored.poll_status, stored.poll_watermark) == (STATUS_OK, END)
    assert counts(caplog)["content_read_partial"] == 1


async def test_a_failed_batch_sends_no_content() -> None:
    rig, _ = content_rig(exchange())
    rig.edge.script[EVENTS] = [500]
    stored = await rig.run()
    assert rig.edge.routes == [SCOPE, EVENTS]
    assert (stored.poll_status, stored.poll_watermark) == (STATUS_INGEST_FAILED, START)


# A 429 also stops content for the rest of the tick: test_poller_pacing covers it.
@pytest.mark.parametrize("failure", [500, 413, 200, httpx.ReadTimeout("slow")])
async def test_a_refused_content_post_falls_back_once_without_content(
    failure: int | Exception, caplog: pytest.LogCaptureFixture
) -> None:
    rows = [gateway_row("corr-a"), gateway_row("corr-b")]
    rig, _ = content_rig(exchange("corr-a"), exchange("corr-b"), records=rows)
    rig.edge.script[INTERACTIONS] = [failure]
    stored = await rig.run()
    assert rig.edge.routes == [SCOPE, INTERACTIONS, INTERACTIONS, EVENTS]  # never retried
    assert rig.edge.batch_ids == [["corr-a"]]
    assert (stored.poll_status, stored.poll_watermark) == (STATUS_OK, END)
    seen = counts(caplog)
    assert (seen["content_posted"], seen["fallback"], seen["content_already_accepted"]) == (1, 1, 0)


async def test_a_failed_fallback_holds_the_window_and_remembers_the_accepted_content(
    caplog: pytest.LogCaptureFixture,
) -> None:
    rig, _ = content_rig(exchange("corr-a"), exchange("corr-b"))
    rig.edge.script = {EVENTS: [202, 500], INTERACTIONS: [202, 500]}
    stored = await rig.run()
    assert rig.edge.batch_ids == [["corr-plain"], ["corr-b"]]
    assert (stored.poll_status, stored.poll_watermark) == (STATUS_INGEST_FAILED, START)
    assert counts(caplog)["content_already_accepted"] == 0
    assert rig.poller.accepted_content.has(stored.id, "corr-a")  # accepted, then held
    assert not rig.poller.accepted_content.has(stored.id, "corr-b")  # refused: may go again


# -- scope lifetime ----------------------------------------------------------------------------


def _slow_rig(later: dict[str, Any]) -> CaptureRig:
    """Four exchanges; each content post takes 40 s, so a 60 s answer ends after two of them."""
    rig, _ = content_rig(*(exchange(f"corr-{n}") for n in range(4)))

    def after(route: str) -> None:
        if route == INTERACTIONS:
            rig.now += timedelta(seconds=40)
            rig.edge.scope = later

    rig.edge.after = after
    return rig


async def test_an_expired_answer_is_asked_again_and_a_withdrawn_policy_stops_content() -> None:
    rig = _slow_rig(DENIED)
    stored = await rig.run()
    assert rig.edge.routes == [SCOPE, EVENTS, INTERACTIONS, INTERACTIONS, SCOPE, EVENTS]
    assert rig.edge.batch_ids == [["corr-plain"], ["corr-2", "corr-3"]]
    assert stored.poll_watermark == END


async def test_a_narrowed_policy_applies_to_the_rest_of_the_window() -> None:
    rig = _slow_rig({**ALLOWED, "parts": ["response"]})
    await rig.run()
    sent = [list(_parts(body)) for body in rig.edge.bodies(INTERACTIONS)]
    assert sent == [["prompt", "response"], ["prompt", "response"], ["response"], ["response"]]


# -- Government --------------------------------------------------------------------------------


@pytest.mark.parametrize("opted_in", [True, False])
async def test_government_is_refused_before_any_request(
    opted_in: bool, caplog: pytest.LogCaptureFixture
) -> None:
    connector = ContentConnector(
        poll_result([gateway_row(GUID)]), GatewayContentResult(items=(exchange(),))
    )
    rig = CaptureRig(connector, cloud="government", allow_unverified_government=opted_in)
    stored = await rig.run()
    assert connector.queries == []
    assert rig.edge.routes == ([EVENTS] if opted_in else [])
    assert stored.poll_status == (STATUS_OK if opted_in else STATUS_REFUSED_GOVERNMENT)
    reasons = [
        r.__dict__["reason"]
        for r in caplog.records
        if getattr(r, "event", None) == "gateway_poll.capture_refused"
    ]
    assert reasons == ["apim_llm_content_government_unverified"]
    assert counts(caplog)["government_skipped"] == 1
