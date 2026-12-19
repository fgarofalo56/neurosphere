"""Readers: matching, label kinds, lineage collapse, paging, caps and failure reasons."""

from __future__ import annotations

import pytest
from neurosphere_connector_purview import DESCRIPTOR, PurviewConnector
from neurosphere_connector_purview.readers import collapse_lineage

from .purview_fakes import (
    BLOB,
    G_BLOB,
    G_SQL,
    OTHER,
    SQL,
    Recorder,
    Tokens,
    account,
    config,
    context,
)


def _connector() -> PurviewConnector:
    return PurviewConnector(DESCRIPTOR.conformance_factory().manifest)


async def test_matched_assets_carry_classification_and_tag_labels() -> None:
    ctx, sink = context(Recorder(account()))
    result = await _connector().collect(ctx)
    run = sink.runs[0]
    refs = {a.asset_ref: a for a in run.assets}
    assert set(refs) == {BLOB, SQL}  # trailing slash folded; the unmatched asset is not carried
    blob = refs[BLOB]
    kinds = {(lb.label_kind, lb.label_id) for lb in blob.labels}
    assert kinds == {
        ("classification", "MICROSOFT.FINANCIAL.US.ABA_ROUTING_NUMBER"),
        ("tag", "Example.Label"),
    }
    assert all(lb.label_kind != "sensitivity_label" for a in run.assets for lb in a.labels)
    assert run.unmatched_assets == 1
    assert run.labels_complete is True
    assert result.coverage.expected_sources == 2
    assert result.coverage.answered_sources == 2
    assert result.coverage.partial is False


async def test_lineage_collapses_through_a_process_node() -> None:
    ctx, sink = context(Recorder(account()))
    await _connector().collect(ctx)
    run = sink.runs[0]
    assert [(e.from_ref, e.to_ref) for e in run.lineage] == [(BLOB, SQL)]
    assert run.lineage_complete is True


async def test_lineage_is_off_by_default() -> None:
    cfg = config(settings={"account_name": "acct-synthetic"})
    recorder = Recorder(account())
    ctx, sink = context(recorder, cfg=cfg)
    await _connector().collect(ctx)
    assert sink.runs[0].lineage == ()
    assert not any("/lineage/" in r.url.path for r in recorder.requests)


async def test_unmatched_targets_create_nothing_and_lower_coverage() -> None:
    ctx, sink = context(Recorder(account()), targets=[BLOB, "https://elsewhere.example/none"])
    result = await _connector().collect(ctx)
    assert {a.asset_ref for a in sink.runs[0].assets} == {BLOB}
    assert result.coverage.expected_sources == 2
    assert result.coverage.answered_sources == 1


async def test_page_cap_makes_the_run_incomplete() -> None:
    ctx, sink = context(Recorder(account(pages=99)))
    result = await _connector().collect(ctx)
    run = sink.runs[0]
    assert run.labels_complete is False
    assert run.lineage_complete is False
    assert result.coverage.partial is True


async def test_failure_after_first_page_keeps_what_was_read_and_is_incomplete() -> None:
    state = {"n": 0}

    def handler(request):  # type: ignore[no-untyped-def]
        import httpx

        state["n"] += 1
        if state["n"] == 1:
            return httpx.Response(
                200,
                json={
                    "value": [{"id": G_BLOB, "qualifiedName": BLOB, "classification": ["A"]}],
                    "continuationToken": "t",
                },
            )
        return httpx.Response(500, json={})

    ctx, sink = context(Recorder(account(override=handler)))
    result = await _connector().collect(ctx)
    assert sink.runs[0].labels_complete is False
    assert result.reason == "purview_vendor_error"


@pytest.mark.parametrize(
    ("code", "reason"),
    [
        (401, "purview_consent_missing"),
        (403, "purview_consent_missing"),
        (404, "purview_not_found"),
        (500, "purview_vendor_error"),
    ],
)
async def test_first_page_failure_records_nothing(code: int, reason: str) -> None:
    ctx, sink = context(Recorder(account(status={"search": code})))
    result = await _connector().collect(ctx)
    assert sink.runs == []
    assert result.reason == reason


async def test_rate_limit_stops_the_run() -> None:
    import httpx

    ctx, sink = context(
        Recorder(account(override=lambda r: httpx.Response(429, headers={"Retry-After": "30"})))
    )
    result = await _connector().collect(ctx)
    assert result.reason == "rate_limited"
    assert sink.runs == []


async def test_empty_listing_never_counts_as_complete() -> None:
    import httpx

    ctx, sink = context(
        Recorder(account(override=lambda r: httpx.Response(200, json={"value": []})))
    )
    await _connector().collect(ctx)
    assert sink.runs[0].labels_complete is False


async def test_missing_binding_credential_and_settings_are_reason_coded() -> None:
    ctx, _ = context(Recorder(account()), extras={})
    assert (await _connector().collect(ctx)).reason == "binding_unavailable"
    ctx, _ = context(Recorder(account()), cfg=config(credential={}))
    assert (await _connector().collect(ctx)).reason == "connector_credential_unavailable"
    ctx, _ = context(Recorder(account()), tokens=Tokens(refuse=True))
    assert (await _connector().collect(ctx)).reason == "connector_credential_unavailable"
    ctx, _ = context(Recorder(account()), cfg=config(settings={"account_name": "Bad Name!"}))
    assert (await _connector().collect(ctx)).reason == "connector_settings_invalid"


def test_collapse_ignores_unmatched_and_self_loops() -> None:
    pairs = [("a", "p"), ("p", "b"), ("b", "q"), ("q", "z")]
    assert collapse_lineage(pairs, {"a": "ra", "b": "rb"}) == [("ra", "rb")]
    assert collapse_lineage([("a", "a")], {"a": "ra"}) == []


def test_sql_and_blob_are_distinct_refs() -> None:
    assert G_SQL != G_BLOB and OTHER not in {BLOB, SQL}
