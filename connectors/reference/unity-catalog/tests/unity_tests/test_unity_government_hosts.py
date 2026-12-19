"""Cloud boundary: Government is refused (no Unity Catalog there) and nothing crosses clouds."""

from __future__ import annotations

import pytest
from neurosphere_connector_unity_catalog import DESCRIPTOR, UnityCatalogConnector
from neurosphere_connector_unity_catalog.hosts import TOKEN_SCOPE, warehouse_id, workspace_host

from .unity_fakes import HOST, Recorder, Tokens, config, context, workspace


def _connector() -> UnityCatalogConnector:
    return UnityCatalogConnector(DESCRIPTOR.conformance_factory().manifest)


async def test_government_run_is_refused_and_calls_nothing() -> None:
    recorder, tokens = Recorder(workspace()), Tokens()
    ctx, sink = context(recorder, cfg=config(cloud="government"), tokens=tokens)
    result = await _connector().collect(ctx)
    assert result.reason == "connector_cloud_unsupported"
    assert recorder.requests == []
    assert tokens.asked == []
    assert sink.runs == []


async def test_commercial_uses_only_the_workspace_host_and_scope() -> None:
    recorder, tokens = Recorder(workspace()), Tokens()
    ctx, _ = context(recorder, tokens=tokens)
    await _connector().collect(ctx)
    assert recorder.hosts == {HOST}
    assert tokens.asked == [TOKEN_SCOPE]


def test_descriptor_lists_only_the_verified_cloud() -> None:
    assert DESCRIPTOR.status == "built"
    assert DESCRIPTOR.mode == "read"
    assert DESCRIPTOR.supported_clouds == ("commercial",)
    assert DESCRIPTOR.allowed_hosts == ("azuredatabricks.net",)
    assert DESCRIPTOR.credential_kinds == ("managed_identity",)
    assert DESCRIPTOR.token_scopes == (TOKEN_SCOPE,)


@pytest.mark.parametrize(
    "bad",
    [
        "azuredatabricks.net",
        "evil-azuredatabricks.net",
        "adb-1.azuredatabricks.net.evil.example",
        "https://adb-1.1.azuredatabricks.net",
        "adb-1.1.azuredatabricks.net/path",
        "adb-1.1.azuredatabricks.net:443",
        "ADB-1.1.azuredatabricks.net",
        "adb-1.1.usgov.databricks.azure.us",
        "",
        None,
    ],
)
def test_workspace_host_cannot_smuggle_a_host(bad: object) -> None:
    assert workspace_host(bad) is None


def test_workspace_host_accepts_the_documented_form() -> None:
    assert workspace_host(HOST) == HOST
    assert warehouse_id("abc123") == "abc123"
    for bad in ("a/b", "", "x" * 65, None, "a b"):
        assert warehouse_id(bad) is None
