"""PRP-120 AC9: a Government config calls no Purview host (labels are not supported there and the
verified cloud list is Commercial only), and Commercial calls only its own account host."""

from __future__ import annotations

from neurosphere_connector_purview import DESCRIPTOR, PurviewConnector
from purview_tests.purview_fakes import (  # pyright: ignore[reportMissingImports]
    HOST,
    Recorder,
    Tokens,
    account,
    config,
    context,
)


def _connector() -> PurviewConnector:
    return PurviewConnector(DESCRIPTOR.conformance_factory().manifest)


async def test_government_run_is_refused_before_any_call_or_token() -> None:
    recorder, tokens = Recorder(account()), Tokens()
    ctx, sink = context(recorder, cfg=config(cloud="government"), tokens=tokens)
    result = await _connector().collect(ctx)
    assert result.reason == "connector_cloud_unsupported"
    assert recorder.requests == []
    assert tokens.asked == []
    assert sink.runs == []


async def test_commercial_reaches_only_the_account_host_and_no_government_host() -> None:
    recorder, tokens = Recorder(account()), Tokens()
    ctx, _ = context(recorder, tokens=tokens)
    await _connector().collect(ctx)
    assert recorder.hosts == {HOST}
    assert not any(h.endswith(("usgovcloudapi.net", ".us")) for h in recorder.hosts)


def test_the_descriptor_lists_only_the_verified_cloud() -> None:
    assert DESCRIPTOR.supported_clouds == ("commercial",)
    assert DESCRIPTOR.allowed_hosts == ("purview.azure.com",)
