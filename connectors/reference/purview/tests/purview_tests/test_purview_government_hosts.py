"""Cloud boundary (PRP-120 AC9): Government is refused and nothing crosses clouds."""

from __future__ import annotations

from neurosphere_connector_purview import DESCRIPTOR, PurviewConnector
from neurosphere_connector_purview.hosts import account_host

from .purview_fakes import HOST, Recorder, Tokens, account, config, context


def _connector() -> PurviewConnector:
    return PurviewConnector(DESCRIPTOR.conformance_factory().manifest)


async def test_government_run_is_refused_and_calls_nothing() -> None:
    recorder, tokens = Recorder(account()), Tokens()
    ctx, sink = context(recorder, cfg=config(cloud="government"), tokens=tokens)
    result = await _connector().collect(ctx)
    assert result.reason == "connector_cloud_unsupported"
    assert recorder.requests == []
    assert tokens.asked == []
    assert sink.runs == []


async def test_commercial_uses_only_the_account_host_and_scope() -> None:
    recorder, tokens = Recorder(account()), Tokens()
    ctx, _ = context(recorder, tokens=tokens)
    await _connector().collect(ctx)
    assert recorder.hosts == {HOST}
    assert tokens.asked == ["https://purview.azure.net/.default"]


def test_descriptor_lists_only_the_verified_cloud() -> None:
    assert DESCRIPTOR.supported_clouds == ("commercial",)
    assert DESCRIPTOR.allowed_hosts == ("purview.azure.com",)
    assert DESCRIPTOR.credential_kinds == ("managed_identity",)


def test_account_names_cannot_smuggle_a_host() -> None:
    assert account_host("acct-1") == "acct-1.purview.azure.com"
    for bad in ("a.evil.example", "acct/../x", "Acct", "a", "", None, "x" * 64, "-bad-"):
        assert account_host(bad) is None
