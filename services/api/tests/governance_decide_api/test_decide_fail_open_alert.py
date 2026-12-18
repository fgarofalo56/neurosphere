"""Fail-open reports from the SDK guard (PRP-114 item 3, acceptance criterion 6).

A guard that answered without the service sends ``X-NS-Guard-Fail-Open: <n>`` on its next
call. The service counts it per producer, writes one content-free
``govpolicy.sdk_fail_open_reported`` record on the governance chain, and publishes one
``sdk_guard_fail_open_reported`` notification on the customer-control domain (deduplicated per
producer per hour). A broken audit store or outbox never costs the caller its decision.
"""

from __future__ import annotations

import logging

import pytest
from decide_api_harness import (  # pyright: ignore[reportMissingImports]
    CONTROL,
    CUSTOMER,
    PRODUCER,
    build_world,
    decision_request,
    producer,
)
from neurosphere_api.governance.decide.alerts import (
    EVENT_CLASS,
    OPERATION_FAIL_OPEN_REPORTED,
    parse_fail_open_header,
)
from neurosphere_api.governance.decide.models import MAX_FAIL_OPEN_REPORT
from neurosphere_core.errors import RateLimitedError

CORR = "corr-test0002"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (None, 0),
        ("", 0),
        ("0", 0),
        ("7", 7),
        (" 12 ", 12),
        ("-3", 0),
        ("1e3", 0),
        ("abc", 0),
        ("9" * 13, 0),
        ("9" * 12, MAX_FAIL_OPEN_REPORT),
    ],
)
def test_header_parsing_is_lenient_and_bounded(raw: str | None, expected: int) -> None:
    assert parse_fail_open_header(raw) == expected


async def test_report_counts_audits_and_notifies_once() -> None:
    world = await build_world()
    answer = await world.service.decide(
        producer(), decision_request(), correlation_id=CORR, fail_open_report=4
    )
    assert answer.effect == "audit"
    row = world.counters.for_customer("commercial", CUSTOMER)[0]
    assert (row.producer_id, row.fail_open_reported) == (PRODUCER, 4)
    assert row.last_fail_open_report_at is not None

    reported = [r for r in await world.records() if r.operation == OPERATION_FAIL_OPEN_REPORTED]
    assert len(reported) == 1
    record = reported[0]
    assert record.outcome is not None and record.outcome.detail == "count=4"
    assert record.correlation_id == CORR
    assert record.actor.principal_pseudonym == "producer." + PRODUCER

    [event] = world.publisher.events
    assert event.event_class == EVENT_CLASS
    assert event.domain_id == CONTROL
    assert event.customer_id == CUSTOMER
    assert event.dedup_key is not None and PRODUCER in event.dedup_key


async def test_no_report_means_no_record_and_no_event() -> None:
    world = await build_world()
    await world.service.decide(producer(), decision_request(), correlation_id=CORR)
    assert all(r.operation != OPERATION_FAIL_OPEN_REPORTED for r in await world.records())
    assert world.publisher.events == []


async def test_outbox_failure_never_costs_the_decision(caplog: pytest.LogCaptureFixture) -> None:
    world = await build_world()
    world.publisher.fail = True
    with caplog.at_level(logging.WARNING):
        answer = await world.service.decide(
            producer(), decision_request(), correlation_id=CORR, fail_open_report=2
        )
    assert answer.effect == "audit"
    assert world.counters.notify_failures == 1
    assert "outbox down" not in caplog.text


async def test_without_a_publisher_the_count_and_record_still_land() -> None:
    world = await build_world(publisher=False)
    await world.service.decide(
        producer(), decision_request(), correlation_id=CORR, fail_open_report=1
    )
    assert world.counters.for_customer("commercial", CUSTOMER)[0].fail_open_reported == 1
    assert any(r.operation == OPERATION_FAIL_OPEN_REPORTED for r in await world.records())


async def test_a_rate_limited_call_reports_nothing() -> None:
    world = await build_world(rate_per_minute=1)
    await world.service.decide(producer(), decision_request(), correlation_id=CORR)
    with pytest.raises(RateLimitedError):
        await world.service.decide(
            producer(), decision_request(), correlation_id=CORR, fail_open_report=5
        )
    assert world.counters.for_customer("commercial", CUSTOMER)[0].fail_open_reported == 0
    assert world.publisher.events == []
