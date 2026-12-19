"""Readers (PRP-118 AC3 connector half): only the in-scope identity's objects and assignments."""

from __future__ import annotations

from neurosphere_connector_entra_identity import DESCRIPTOR, EntraIdentityConnector
from neurosphere_connector_entra_identity.connector import parse_arm_scopes

from .entra_fakes import (
    CLIENT,
    OBJECT,
    SCOPE,
    Recorder,
    config,
    context,
    ident,
    tenant,
)

ALL_ON = {"arm_scopes": SCOPE, "include_directory_roles": True, "include_delegated_grants": True}


async def _run(settings: dict[str, object] | None = None, **kw: object):  # type: ignore[no-untyped-def]
    recorder = Recorder(tenant(**kw))  # type: ignore[arg-type]
    ctx, sink = context(recorder, targets=[ident()], cfg=config(settings=settings))
    result = await EntraIdentityConnector(DESCRIPTOR.conformance_factory().manifest).collect(ctx)
    return result, sink, recorder


async def test_all_surfaces_collected_for_one_identity() -> None:
    result, sink, _recorder = await _run(ALL_ON)
    assert result.reason is None
    (obs,) = sink.records
    assert obs.collection == "collected"
    assert obs.reason is None
    assert set(obs.surfaces) == {"directory", "azure_rbac"}
    kinds = sorted(e.grant_kind for e in obs.entitlements)
    assert kinds == [
        "app_role_assignment",
        "azure_role_assignment",
        "delegated_permission_grant",
        "delegated_permission_grant",
        "directory_role",
    ]
    assert obs.complete_kinds == frozenset(kinds)
    arm = next(e for e in obs.entitlements if e.grant_kind == "azure_role_assignment")
    assert arm.role_or_permission == "2a2b9908-6ea1-4ae2-8e65-a410df84e7d1"
    assert arm.scope_ref == SCOPE and arm.target_kind == "arm_scope"
    grants = {e.role_or_permission for e in obs.entitlements if e.target_kind == "entra_object"}
    assert {"User.Read", "Mail.ReadWrite"} <= grants


async def test_requests_name_only_the_identity_never_list_the_tenant() -> None:
    _, _, recorder = await _run(ALL_ON)
    paths = [str(r.url) for r in recorder.requests]
    assert all(r.method == "GET" for r in recorder.requests)
    assert any(f"servicePrincipals(appId='{CLIENT}')" in p for p in paths)
    for request in recorder.requests:
        path = request.url.path
        # No tenant-wide enumeration: no /users, /groups or bare /servicePrincipals list.
        assert not path.endswith(("/users", "/groups", "/servicePrincipals"))
        assert "/users" not in path and "/groups" not in path
        if "servicePrincipals/" in path:
            assert f"/servicePrincipals/{OBJECT}/" in path
    arm = [r for r in recorder.requests if r.url.host == "management.azure.com"]
    assert arm and all(f"assignedTo('{OBJECT}')" in r.url.params["$filter"] for r in arm)
    assert all(r.url.params["api-version"] == "2022-04-01" for r in arm)


async def test_defaults_skip_the_broad_surfaces_and_say_partial() -> None:
    result, sink, recorder = await _run({"arm_scopes": SCOPE})
    (obs,) = sink.records
    assert obs.collection == "partial"
    assert obs.reason == "surface_not_enabled"
    assert not any("oauth2PermissionGrants" in r.url.path for r in recorder.requests)
    assert not any("roleManagement" in r.url.path for r in recorder.requests)
    assert result.coverage.partial is True


async def test_unparseable_items_are_skipped_not_guessed() -> None:
    _, sink, _ = await _run(ALL_ON)
    roles = [e for e in sink.records[0].entitlements if e.grant_kind == "app_role_assignment"]
    assert [e.role_or_permission for e in roles] == ["00000000-0000-4000-8000-0000000000c1"]


async def test_identity_without_client_id_is_not_collected() -> None:
    recorder = Recorder(tenant())
    ctx, sink = context(recorder, targets=[ident(client=None)])
    await EntraIdentityConnector(DESCRIPTOR.conformance_factory().manifest).collect(ctx)
    assert [(o.collection, o.reason) for o in sink.records] == [
        ("not_collected", "identity_lookup_unsupported")
    ]
    assert recorder.requests == []


def test_arm_scopes_are_bounded_and_shaped() -> None:
    assert parse_arm_scopes(f"{SCOPE}, {SCOPE}/") == (SCOPE,)
    assert parse_arm_scopes("") == ()
    for bad in (
        "/subscriptions/x/resourceGroups/rg/providers/Microsoft.Storage/accounts/a",
        "https://management.azure.com/subscriptions/x",
        ",".join(f"/subscriptions/s{i}" for i in range(17)),
    ):
        try:
            parse_arm_scopes(bad)
        except ValueError:
            continue
        raise AssertionError(bad)


async def test_invalid_scopes_setting_reports_every_identity() -> None:
    recorder = Recorder(tenant())
    ctx, sink = context(recorder, targets=[ident()], cfg=config(settings={"arm_scopes": "x"}))
    result = await EntraIdentityConnector(DESCRIPTOR.conformance_factory().manifest).collect(ctx)
    assert result.reason == "connector_settings_invalid"
    assert [o.collection for o in sink.records] == ["not_collected"]
    assert recorder.requests == []
