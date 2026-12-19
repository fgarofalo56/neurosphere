"""Paging caps, throttling and consent degradation (PRP-118 AC4/AC7 connector half)."""

from __future__ import annotations

import httpx
from neurosphere_connector_entra_identity import DESCRIPTOR, EntraIdentityConnector
from neurosphere_connector_entra_identity.client import MAX_PAGES_PER_LIST

from .entra_fakes import SCOPE, Recorder, Tokens, config, context, ident, tenant


def _connector() -> EntraIdentityConnector:
    return EntraIdentityConnector(DESCRIPTOR.conformance_factory().manifest)


async def test_paging_follows_next_link_on_the_same_host() -> None:
    recorder = Recorder(tenant(pages=3))
    ctx, sink = context(recorder, targets=[ident()])
    await _connector().collect(ctx)
    pages = [r for r in recorder.requests if r.url.path.endswith("/appRoleAssignments")]
    assert len(pages) == 3
    (obs,) = sink.records
    assert "app_role_assignment" in obs.complete_kinds


async def test_page_cap_truncates_and_nothing_ends() -> None:
    recorder = Recorder(tenant(pages=MAX_PAGES_PER_LIST + 5))
    ctx, sink = context(recorder, targets=[ident()])
    await _connector().collect(ctx)
    pages = [r for r in recorder.requests if r.url.path.endswith("/appRoleAssignments")]
    assert len(pages) == MAX_PAGES_PER_LIST
    (obs,) = sink.records
    assert obs.collection == "partial"
    assert "app_role_assignment" not in obs.complete_kinds  # truncated: no valid_to change


async def test_next_link_to_another_host_is_not_followed() -> None:
    base = tenant()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/appRoleAssignments"):
            return httpx.Response(
                200, json={"value": [], "@odata.nextLink": "https://elsewhere.example/next"}
            )
        return base(request)

    recorder = Recorder(handler)
    ctx, sink = context(recorder, targets=[ident()])
    await _connector().collect(ctx)
    assert "elsewhere.example" not in recorder.hosts
    assert "app_role_assignment" not in sink.records[0].complete_kinds


async def test_429_stops_the_run_and_unreached_identities_stay_not_collected() -> None:
    recorder = Recorder(tenant(status={"roleAssignments": 429}))
    ctx, sink = context(recorder, targets=[ident(1), ident(2), ident(3)])
    result = await _connector().collect(ctx)
    assert result.reason == "rate_limited"
    assert [(o.collection, o.reason) for o in sink.records] == [
        ("not_collected", "rate_limited")
    ] * 3
    # One identity reached the throttled call; the others were never requested.
    assert sum("appId=" in str(r.url) for r in recorder.requests) == 1


async def test_graph_403_is_consent_missing_per_identity() -> None:
    recorder = Recorder(tenant(status={"servicePrincipals": 403}))
    ctx, sink = context(recorder, targets=[ident()])
    await _connector().collect(ctx)
    assert [(o.collection, o.reason) for o in sink.records] == [
        ("not_collected", "identity_consent_missing")
    ]


async def test_arm_403_leaves_the_directory_plane_collected() -> None:
    recorder = Recorder(tenant(status={"Microsoft.Authorization": 403}))
    ctx, sink = context(recorder, targets=[ident()], cfg=config(settings={"arm_scopes": SCOPE}))
    await _connector().collect(ctx)
    (obs,) = sink.records
    assert obs.collection == "partial"
    assert obs.reason == "identity_consent_missing"
    assert obs.surfaces == ("directory",)
    assert "azure_role_assignment" not in obs.complete_kinds


async def test_missing_credential_or_refused_token_reports_not_collected() -> None:
    for cfg, tokens in (
        (config(credential={}), Tokens()),
        (config(), Tokens(refuse=True)),
    ):
        recorder = Recorder(tenant())
        ctx, sink = context(recorder, targets=[ident(1), ident(2)], cfg=cfg, tokens=tokens)
        result = await _connector().collect(ctx)
        assert result.reason == "connector_credential_unavailable"
        assert {(o.collection, o.reason) for o in sink.records} == {
            ("not_collected", "connector_credential_unavailable")
        }
        assert recorder.requests == []


async def test_without_the_binding_the_connector_touches_nothing() -> None:
    recorder = Recorder(tenant())
    ctx, _ = context(recorder, extras={})
    result = await _connector().collect(ctx)
    assert result.reason == "binding_unavailable"
    assert recorder.requests == []
