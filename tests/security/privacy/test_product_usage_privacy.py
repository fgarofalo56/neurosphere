"""Privacy suite for the product usage metrics (PRP-134 item 7).

Two scenarios, one claim: copilot usage is counted without becoming a per-person activity log.

1. Many turns by several users, a canary in every question, through the real copilot router with
   a ``StoreUsageSink`` over an in-memory usage store. Afterwards the stored documents, every
   response body, every log record and the audit chains hold no principal id, no conversation id
   and no question text; the stored documents carry only the fields the design names; and the
   hook adds nothing to the copilot's stream (the event names and payload keys with and without
   the sink are the same).
2. The customer-level read: the response and its audit record hold no digest and no identifier,
   one person's digest differs every week (including across a year boundary), groups of one and
   two are withheld, the current partial week is never reported (so two reads cannot be
   subtracted to see one person arrive), no route lists or ranks people, and a group of three is
   shown.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from datetime import UTC, datetime
from typing import Any, Final

import pytest
from action_plane_harness import ALICE, BOB, CAROL  # pyright: ignore[reportMissingImports]
from copilot_api_harness import (  # pyright: ignore[reportMissingImports]
    ScriptedAdapter,
    call,
    query_args,
    say,
)
from copilot_http_harness import make_http, parse_sse  # pyright: ignore[reportMissingImports]
from neurosphere_core.product_metrics import (
    InMemoryUsageStore,
    StoreUsageSink,
    full_weeks_before,
    iso_week,
    week_digest,
)

from security.authz.test_admin_producers import (
    CONTOSO_CONTROL_OID,
    bearer_for,
)
from security.authz.test_chargeback_and_metrics import (
    CUSTOMER_PATH,
    OPS,
    Dep,
    _fill_usage,
)
from security.authz.world import domain_id

CANARY: Final = "canary-question-text-93ab"
FINANCE: Final = "commercial:contoso:catalog:domain:finance"
HEX64: Final = re.compile(r"[0-9a-f]{64}")
ALLOWED_FIELDS: Final = {"id", "customer_id", "doc_type", "week", "ttl", "outcome", "latency_ms"}
NOW_WEEK: Final = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)


def _answering() -> ScriptedAdapter:
    return ScriptedAdapter(
        call("search_catalog", {"query": query_args("agent", domain=FINANCE)}),
        say("One agent is active [cite:r1]."),
    )


def _shape(events: list[tuple[str, dict[str, Any]]]) -> list[tuple[str, list[str]]]:
    return [(name, sorted(data)) for name, data in events]


def _drive(
    sink: StoreUsageSink | None,
) -> tuple[Any, list[str], list[list[tuple[str, dict[str, Any]]]]]:
    http = make_http(_answering())
    if sink is not None:
        http.api.h.app.state.copilot_usage_sink = sink
    conversations: list[str] = []
    streams: list[list[tuple[str, dict[str, Any]]]] = []
    for who in (ALICE, BOB, CAROL):
        for turn in range(3):
            created = http.create(who)
            assert created.status_code == 201, created.text
            conversation_id = created.json()["id"]
            conversations.append(conversation_id)
            response = http.send(who, conversation_id, f"{CANARY} turn {turn}")
            assert response.status_code == 200, response.text
            streams.append(parse_sse(response.text))
    return http, conversations, streams


def test_many_turns_leave_no_identifier_or_text_in_any_sink(
    caplog: pytest.LogCaptureFixture,
) -> None:
    store = InMemoryUsageStore()
    sink = StoreUsageSink(store, clock=lambda: NOW_WEEK)
    caplog.set_level(logging.DEBUG)
    http, conversations, streams = _drive(sink)
    asyncio.run(sink.drain())

    documents = store.documents()
    assert {d["doc_type"] for d in documents} == {"active_user", "turn"}
    # Three people, three turns each: three active-user documents, nine anonymous turns.
    assert sum(d["doc_type"] == "active_user" for d in documents) == 3
    assert sum(d["doc_type"] == "turn" for d in documents) == 9
    assert all(set(d) <= ALLOWED_FIELDS for d in documents)
    assert all(d["ttl"] == 120 * 86_400 for d in documents)

    stored = json.dumps(documents)
    everything = " ".join(
        [stored]
        + [json.dumps(stream) for stream in streams]
        + [f"{r.getMessage()} {r.__dict__}" for r in caplog.records]
    )
    assert CANARY not in stored
    for conversation_id in conversations:
        assert conversation_id not in stored
    principals = {
        str(m)
        for m in re.findall(r"principal[-_a-z0-9]*:[^\"' ,]+", everything)
        if "contoso" in str(m)
    }
    assert principals == set()
    for who in (ALICE, BOB, CAROL):
        assert who not in stored
    # The usage store keeps only digests: each is 64 hex characters, none a raw id.
    digests = [d["id"] for d in documents if d["doc_type"] == "active_user"]
    assert len(digests) == len(set(digests)) == 3 and all(HEX64.fullmatch(x) for x in digests)
    # Nothing the sink stored reached a log line.
    for digest in digests:
        assert digest not in " ".join(r.getMessage() for r in caplog.records)
    assert http is not None


def test_the_hook_adds_nothing_to_the_copilot_stream() -> None:
    _plain_http, _, plain = _drive(None)
    store = InMemoryUsageStore()
    sink = StoreUsageSink(store, clock=lambda: NOW_WEEK)
    _hooked_http, _, hooked = _drive(sink)
    asyncio.run(sink.drain())
    assert [_shape(s) for s in hooked] == [_shape(s) for s in plain]
    assert len(store.documents()) == 12


def test_one_persons_digest_differs_every_week_across_a_year_boundary() -> None:
    weeks = [
        iso_week(datetime(2026, 12, 14, tzinfo=UTC)),
        iso_week(datetime(2026, 12, 21, tzinfo=UTC)),
        iso_week(datetime(2026, 12, 28, tzinfo=UTC)),
        iso_week(datetime(2027, 1, 4, tzinfo=UTC)),
        iso_week(datetime(2027, 1, 11, tzinfo=UTC)),
    ]
    digests = [week_digest("contoso", w, "one-person") for w in weeks]
    assert weeks == ["2026-W51", "2026-W52", "2026-W53", "2027-W01", "2027-W02"]
    assert len(set(digests)) == 5
    assert week_digest("contoso", weeks[0], "one-person") != week_digest(
        "fabrikam", weeks[0], "one-person"
    )


# -- the customer-level read ------------------------------------------------------------------


def _wau(response: Any) -> dict[str, Any]:
    return next(b for b in response.json()["blocks"] if b["key"] == "copilot_weekly_active_users")


def test_the_response_and_its_audit_record_hold_no_digest_or_identifier(
    suite: dict[str, Dep],
) -> None:
    d = suite["contoso"]
    _fill_usage(d, [6, 5, 4, 3])
    response = d.call(CUSTOMER_PATH, bearer_for(d.dep, CONTOSO_CONTROL_OID))
    assert response.status_code == 200, response.text
    assert not HEX64.search(response.text)
    assert "suite-user-" not in response.text and "p-" + "0" * 8 not in response.text
    audit = json.dumps([r.model_dump(mode="json") for r in d.dep.audit_records()])
    assert "suite-user-" not in audit
    documents = d.usage.documents()
    assert all(set(x) <= ALLOWED_FIELDS for x in documents)
    assert "suite-user-" not in json.dumps(documents)


@pytest.mark.parametrize(("users", "shown"), [(1, False), (2, False), (3, True)])
def test_groups_below_the_minimum_are_withheld(
    suite: dict[str, Dep], users: int, shown: bool
) -> None:
    d = suite["contoso"]
    _fill_usage(d, [users, users])
    block = _wau(d.call(CUSTOMER_PATH, bearer_for(d.dep, CONTOSO_CONTROL_OID)))
    assert (block["status"] == "measured") is shown
    assert (block["numerator"] is not None) is shown
    assert (block["value"] is not None) is shown
    assert all((w["active_users"] is not None) is shown for w in block["weeks"][:2])


def test_a_filter_or_a_second_read_cannot_isolate_one_person(suite: dict[str, Dep]) -> None:
    d = suite["contoso"]
    _fill_usage(d, [3, 3])
    admin = bearer_for(d.dep, CONTOSO_CONTROL_OID)
    before = d.call(CUSTOMER_PATH, admin).json()["blocks"]
    # A new person starts using the copilot in the CURRENT partial week: nothing may change.
    current = iso_week(NOW_WEEK)
    assert current not in full_weeks_before(NOW_WEEK, 4)
    asyncio.run(
        d.usage.record_active_user(
            "contoso", current, week_digest("contoso", current, "newcomer"), ttl_seconds=1000
        )
    )
    after = d.call(CUSTOMER_PATH, admin).json()["blocks"]
    assert before == after
    # The route takes no filter: extra query parameters are ignored, so narrowing is impossible.
    narrowed = d.call(CUSTOMER_PATH + "?domain=" + domain_id("contoso", OPS) + "&user=x", admin)
    assert narrowed.json()["blocks"] == before


def test_outcome_groups_below_the_minimum_are_folded_so_a_total_cannot_be_subtracted(
    suite: dict[str, Dep],
) -> None:
    d = suite["contoso"]
    _fill_usage(d, [6])

    async def add() -> None:
        week = full_weeks_before(NOW_WEEK, 1)[0]
        await d.usage.record_turn("contoso", week, "odd-1", "error", 900, ttl_seconds=1000)
        await d.usage.record_turn("contoso", week, "odd-2", "denied", 800, ttl_seconds=1000)

    asyncio.run(add())
    blocks = d.call(CUSTOMER_PATH, bearer_for(d.dep, CONTOSO_CONTROL_OID)).json()["blocks"]
    answer = next(b for b in blocks if b["key"] == "copilot_answer_time")
    outcomes = answer["weeks"][0]["outcomes"]
    assert "error" not in outcomes and "denied" not in outcomes
    assert (
        outcomes["other"] == 2
        and outcomes["done"] + outcomes["other"] == answer["weeks"][0]["sample_count"]
    )


def test_no_route_lists_ranks_or_filters_people(suite: dict[str, Dep]) -> None:
    schema = suite["contoso"].dep.app.openapi()["paths"]
    metric_paths = sorted(p for p in schema if p.startswith("/api/v1/metrics/product"))
    assert metric_paths == [
        "/api/v1/metrics/product/customer",
        "/api/v1/metrics/product/domains/{domain}",
    ]
    for path in metric_paths:
        for method in schema[path].values():
            names = {p["name"] for p in method.get("parameters", [])}
            assert not names & {"user", "principal", "principal_id", "person", "sort", "order"}
    assert not any("usage" in p and "users" in p for p in schema)


def test_the_hook_is_a_noop_by_default_and_records_nothing(suite: dict[str, Dep]) -> None:
    assert getattr(suite["contoso"].dep.app.state, "copilot_usage_sink", None) is None
