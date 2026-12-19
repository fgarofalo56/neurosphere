"""Readers: tag rule, matching, lineage between matched tables, paging, caps and failures."""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from neurosphere_connector_unity_catalog import DESCRIPTOR, UnityCatalogConnector
from neurosphere_connector_unity_catalog.connector import parse_catalogs
from neurosphere_connector_unity_catalog.readers import tag_label

from .unity_fakes import (
    CUSTOMERS,
    HOST,
    ORDERS,
    WAREHOUSE,
    Recorder,
    config,
    context,
    ok,
    workspace,
)


def _connector() -> UnityCatalogConnector:
    return UnityCatalogConnector(DESCRIPTOR.conformance_factory().manifest)


async def test_matched_tables_carry_classifications_and_governed_tags() -> None:
    ctx, sink = context(Recorder(workspace()))
    result = await _connector().collect(ctx)
    run = sink.runs[0]
    assert run.system == "unity_catalog"
    refs = {a.asset_ref: a for a in run.assets}
    assert set(refs) == {ORDERS, CUSTOMERS}  # mixed-case column rows folded to lowercase
    orders = {(lb.label_kind, lb.label_id) for lb in refs[ORDERS].labels}
    assert orders == {
        ("classification", "class.email_address"),
        ("tag", "sensitivity=confidential"),
    }  # the ungoverned data_owner tag is not carried
    customers = {(lb.label_kind, lb.label_id) for lb in refs[CUSTOMERS].labels}
    assert customers == {
        ("classification", "class.email_address"),
        ("classification", "class.us_ssn"),
    }
    assert run.unmatched_assets == 1
    assert run.labels_complete is True
    assert result.coverage.expected_sources == 2
    assert result.coverage.answered_sources == 2
    assert result.coverage.partial is False


async def test_lineage_only_between_matched_tables() -> None:
    ctx, sink = context(Recorder(workspace()))
    await _connector().collect(ctx)
    run = sink.runs[0]
    assert [(e.from_ref, e.to_ref) for e in run.lineage] == [(ORDERS, CUSTOMERS)]
    assert run.lineage_complete is True


async def test_lineage_is_off_unless_asked() -> None:
    settings = {"workspace_host": HOST, "warehouse_id": WAREHOUSE, "catalogs": "main"}
    recorder = Recorder(workspace())
    ctx, sink = context(recorder, cfg=config(settings=settings))
    await _connector().collect(ctx)
    assert sink.runs[0].lineage == ()
    assert not any("table_lineage" in s for s in recorder.statements)


async def test_governed_table_unreadable_keeps_classifications_and_removes_nothing() -> None:
    ctx, sink = context(Recorder(workspace(status={"GOVERNED_TAGS": 403})))
    result = await _connector().collect(ctx)
    run = sink.runs[0]
    kinds = {lb.label_kind for a in run.assets for lb in a.labels}
    assert kinds == {"classification"}
    assert run.labels_complete is False
    assert run.lineage == ()  # lineage is read only after a complete tag read
    assert result.reason == "unity_consent_missing"
    assert result.coverage.partial is True


@pytest.mark.parametrize(
    "body",
    [
        ok([["main", "sales", "orders", "class.x", ""]], manifest={"truncated": True}),
        {"status": {"state": "CANCELED"}},
        {"status": {"state": "SUCCEEDED"}, "result": {"data_array": [["too", "short"]]}},
    ],
)
async def test_truncated_or_failed_statement_is_partial(body: dict[str, Any]) -> None:
    ctx, sink = context(Recorder(workspace(bodies={"TABLE_TAGS": body})))
    await _connector().collect(ctx)
    assert sink.runs[0].labels_complete is False


async def test_nothing_read_records_nothing() -> None:
    codes = {"GOVERNED_TAGS": 403, "TABLE_TAGS": 403, "COLUMN_TAGS": 403}
    ctx, sink = context(Recorder(workspace(status=codes)))
    result = await _connector().collect(ctx)
    assert sink.runs == []
    assert result.reason == "unity_consent_missing"


async def test_rate_limit_stops_the_run() -> None:
    ctx, sink = context(Recorder(workspace(status={"TABLE_TAGS": 429})))
    result = await _connector().collect(ctx)
    assert result.reason == "rate_limited"
    assert sink.runs == []


async def test_result_chunks_are_followed_within_the_cap() -> None:
    first = ok(
        [["main", "sales", "orders", "class.a", ""]],
        result={
            "data_array": [["main", "sales", "orders", "class.a", ""]],
            "next_chunk_internal_link": "/api/2.0/sql/statements/stmt-synthetic/result/chunks/1",
        },
    )

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(
                200,
                json={
                    "data_array": [["main", "sales", "orders", "class.b", ""]],
                    "next_chunk_internal_link": None,
                },
            )
        return workspace(bodies={"TABLE_TAGS": first})(request)

    ctx, sink = context(Recorder(handler))
    await _connector().collect(ctx)
    orders = next(a for a in sink.runs[0].assets if a.asset_ref == ORDERS)
    assert {"class.a", "class.b"} <= {lb.label_id for lb in orders.labels}
    assert sink.runs[0].labels_complete is True


async def test_a_foreign_chunk_link_is_refused() -> None:
    body = ok(
        [],
        result={"data_array": [], "next_chunk_internal_link": "https://evil.example/x"},
    )
    recorder = Recorder(workspace(bodies={"TABLE_TAGS": body}))
    ctx, sink = context(recorder)
    await _connector().collect(ctx)
    assert all(r.method == "POST" for r in recorder.requests)
    assert sink.runs[0].labels_complete is False


def test_tag_rule() -> None:
    governed = frozenset({"sensitivity"})
    assert tag_label("class.email_address", "", None) is not None
    assert tag_label("sensitivity", "x", None) is None  # governed set unknown: only class.*
    label = tag_label("sensitivity", "x", governed)
    assert label is not None and label.label_id == "sensitivity=x"
    bare = tag_label("sensitivity", None, governed)
    assert bare is not None and bare.label_id == "sensitivity"
    assert tag_label("team", "x", governed) is None
    assert tag_label("", "x", governed) is None


@pytest.mark.parametrize("bad", ["", "a,b,c,d,e,f,g,h,i", "a.b", "a b", "100%", None, 3])
def test_catalog_setting_is_bounded(bad: object) -> None:
    with pytest.raises(ValueError):
        parse_catalogs(bad)


def test_catalog_setting_lowercases() -> None:
    assert parse_catalogs(" Main , dev_01 ,main") == ("main", "dev_01")


async def test_settings_invalid_calls_nothing() -> None:
    recorder = Recorder(workspace())
    ctx, sink = context(recorder, cfg=config(settings={"workspace_host": "x", "catalogs": "m"}))
    result = await _connector().collect(ctx)
    assert result.reason == "connector_settings_invalid"
    assert recorder.requests == [] and sink.runs == []
