"""PRP-93 item 4: the authz builder with ``NS_AUTH_PROVIDER=oidc``."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

import pytest
from authz.authz_helpers import (  # pyright: ignore[reportMissingImports]
    CUSTOMER,
    FINANCE,
    TENANT,
)
from neurosphere_api import main
from neurosphere_core.auth.jwt import JwtValidator
from neurosphere_core.auth.jwt.config import DEV_ISSUER_BASE
from neurosphere_core.auth.oidc import OidcValidator
from neurosphere_core.auth.scope import ScopeDeriver
from neurosphere_core.cloud import CloudName, Settings
from neurosphere_workers.runtime.identity import EnvClaimsSource

from .oidc_app import (
    INJECTIONS,
    ISSUER,
    JWKS_URI,
    KNOWN,
    LABEL,
    UNKNOWN,
    compose_oidc,
    oidc_env,
    principal_id,
    provider,
    token,
)

ME = "/api/v1/me/domains"
PROD = {
    "NS_AUTH_PSEUDONYM_KEY": "k" * 40,
    "NS_AUTH_PSEUDONYM_KEY_REFERENCE": "https://ns-test-kv.vault.azure.net/secrets/pseudonym",
}


def test_oidc_token_is_authorized_by_the_policy_store(monkeypatch: pytest.MonkeyPatch) -> None:
    oidc_env(monkeypatch)
    app = compose_oidc()
    assert app.composed.registry.get("authz").state == "ok", app.composed.registry.get("authz")
    state = app.composed.app.state.authz
    assert isinstance(state.authenticator, OidcValidator)
    assert isinstance(state.scope_source, ScopeDeriver)
    assert state.scope_source.config.tenant_id == LABEL
    with provider() as jwks, app.composed.client() as client:
        response = client.get(ME, headers=app.bearer())
    assert response.status_code == 200, response.text
    assert [item["domain_id"] for item in response.json()["items"]] == [FINANCE]
    assert jwks.call_count == 1


def test_a_principal_without_policy_is_forbidden(monkeypatch: pytest.MonkeyPatch) -> None:
    oidc_env(monkeypatch)
    app = compose_oidc()
    with provider(), app.composed.client() as client:
        assert client.get(ME, headers=app.bearer(UNKNOWN)).status_code == 403
        # The subject is case sensitive: another spelling is another person.
        assert client.get(ME, headers=app.bearer(KNOWN.lower())).status_code == 403


@pytest.mark.parametrize(
    ("claims", "reason"),
    [
        ({"iss": f"{ISSUER}/"}, "wrong_issuer"),
        ({"aud": "account"}, "wrong_audience"),
        ({"exp": 1}, "token_expired"),
        ({"sub": None}, "missing_claim"),
        ({"kid": "rotated-away"}, "unknown_kid"),
    ],
)
def test_a_refused_token_is_401_with_the_reason_only(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    claims: dict[str, Any],
    reason: str,
) -> None:
    caplog.set_level(logging.DEBUG)
    oidc_env(monkeypatch)
    app = compose_oidc()
    raw = token(app.clock, **claims)
    with provider(), app.composed.client() as client:
        response = client.get(ME, headers={"Authorization": f"Bearer {raw}"})
    assert response.status_code == 401
    assert response.json()["reason"] == reason
    for text in (response.text, caplog.text):
        assert raw not in text
        assert KNOWN not in text


@pytest.mark.parametrize("shape", sorted(INJECTIONS))
def test_token_roles_never_change_the_derived_scope(
    monkeypatch: pytest.MonkeyPatch, shape: str
) -> None:
    env, injected = INJECTIONS[shape]
    oidc_env(monkeypatch, **env)
    app = compose_oidc()
    state = app.composed.app.state.authz

    async def derive(subject: str, **claims: Any) -> Any:
        verified = await state.authenticator.validate(token(app.clock, subject, **claims))
        return verified, await state.scope_source.derive(verified)

    async def run() -> None:
        for subject in (KNOWN, UNKNOWN):
            plain_claims, plain = await derive(subject)
            claims, scope = await derive(subject, **injected)
            assert (claims.roles, claims.groups) != (plain_claims.roles, plain_claims.groups)
            assert scope.scope.to_contract() == plain.scope.to_contract()
            assert scope.assignment_ids == plain.assignment_ids
            assert scope.claim_grants == ()

    with provider():
        asyncio.run(run())


async def test_api_and_worker_derive_the_same_principal_id(monkeypatch: pytest.MonkeyPatch) -> None:
    subject = "1269d4c9-195d-4005-8b30-355905bc0b12"
    oidc_env(
        monkeypatch,
        NS_AUTH_OIDC_IDENTITY_TYPE_CLAIM="kind",
        NS_AUTH_OIDC_APP_IDENTITY_VALUES="app",
    )
    app = compose_oidc()
    state = app.composed.app.state.authz
    source = EnvClaimsSource(Settings(env="local"), tenant_id=LABEL, object_id=subject)
    own = await source.claims()
    with provider():
        presented = await state.authenticator.validate(token(app.clock, subject, kind="app"))
    # The worker's clock is the wall clock; only the identity matters here.
    own = own.model_copy(update={"expires_at": presented.expires_at})
    scopes = [(await state.scope_source.derive(c)).scope for c in (own, presented)]
    ids = [scope.to_contract().principal.principal_id.root for scope in scopes]
    assert ids == [principal_id(subject, "service_principal")] * 2


REFUSALS: list[tuple[dict[str, str | None], str]] = [
    ({"NS_AUTH_OIDC_ISSUER": None}, "oidc_issuer_missing"),
    ({"NS_AUTH_OIDC_JWKS_URI": None}, "oidc_jwks_uri_missing"),
    ({"NS_AUTH_OIDC_AUDIENCES": None}, "oidc_audiences_missing"),
    ({"NS_AUTH_OIDC_TENANT_LABEL": None}, "oidc_tenant_label_missing"),
    ({"NS_AUTH_OIDC_SUBJECT_CLAIM": None}, "oidc_subject_claim_missing"),
    ({"NS_AUTH_OIDC_AUDIENCES": "*"}, "oidc_audience_invalid"),
    ({"NS_AUTH_OIDC_JWKS_URI": "https://keys.example.test/k"}, "oidc_jwks_origin_mismatch"),
    ({"NS_AUTH_ROLE_MAPPINGS": "{}"}, "role_mapping_provider_unsupported"),
    ({"NS_AUTH_CUSTOMER_ID": "Not A Slug"}, "scope_config_invalid"),
]


@pytest.mark.parametrize(("env", "reason"), REFUSALS, ids=[r[1] for r in REFUSALS])
def test_unsafe_configuration_disables_authz(
    monkeypatch: pytest.MonkeyPatch, env: dict[str, str | None], reason: str
) -> None:
    oidc_env(monkeypatch, **env)
    app = compose_oidc()
    status = app.composed.registry.get("authz")
    assert (status.state, status.reason) == ("failed", reason)
    assert not hasattr(app.composed.app.state, "authz")
    with app.composed.client() as client:
        response = client.get(ME, headers=app.bearer())
    assert response.status_code == 503
    assert response.json()["reason"] == "authz_unconfigured"


@pytest.mark.parametrize("env", ["dev", "test", "staging", "prod"])
def test_dev_issuer_cannot_enter_through_oidc(monkeypatch: pytest.MonkeyPatch, env: str) -> None:
    dev = f"{DEV_ISSUER_BASE}/{TENANT}/v2.0"
    oidc_env(monkeypatch, **PROD, NS_AUTH_OIDC_ISSUER=dev, NS_AUTH_OIDC_JWKS_URI=f"{dev}/keys")
    monkeypatch.setattr(
        "neurosphere_api.runtime.compose.refuse_overrides_outside_local", lambda *_: None
    )
    app = compose_oidc(Settings(env=env, cloud=CloudName.COMMERCIAL))  # pyright: ignore[reportArgumentType]
    status = app.composed.registry.get("authz")
    assert (status.state, status.reason) == ("failed", "oidc_dev_issuer_outside_local")


def test_government_refuses_oidc(monkeypatch: pytest.MonkeyPatch) -> None:
    oidc_env(monkeypatch)
    app = compose_oidc(Settings(env="local", cloud=CloudName.GOVERNMENT))
    assert app.composed.registry.get("authz").reason == "oidc_government_unsupported"


@pytest.mark.parametrize("tenant", [None, "not-a-guid", TENANT])
def test_the_entra_tenant_setting_is_ignored(
    monkeypatch: pytest.MonkeyPatch, tenant: str | None
) -> None:
    oidc_env(monkeypatch, NS_AUTH_TENANT_ID=tenant)
    app = compose_oidc()
    assert app.composed.registry.get("authz").state == "ok"
    assert app.composed.app.state.authz.scope_source.config.tenant_id == LABEL


def test_unknown_provider_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    oidc_env(monkeypatch, NS_AUTH_PROVIDER="saml")
    status = compose_oidc().composed.registry.get("authz")
    assert (status.state, status.reason) == ("failed", "auth_settings_invalid")


@pytest.mark.parametrize("value", [None, "", "entra"])
def test_entra_stays_the_default(monkeypatch: pytest.MonkeyPatch, value: str | None) -> None:
    """The OIDC settings alone change nothing."""
    oidc_env(
        monkeypatch,
        NS_AUTH_PROVIDER=value,
        NS_AUTH_TENANT_ID=TENANT,
        NS_AUTH_AUDIENCES="api://neurosphere",
    )
    monkeypatch.setenv("NS_ENV", "local")
    monkeypatch.setenv("NS_COSMOS_KEY", "ZW11bGF0b3I=")
    app = main.create()
    assert isinstance(app.state.authz.authenticator, JwtValidator)
    assert app.state.authz.scope_source.config.tenant_id == TENANT
    assert app.state.authz.scope_source.config.customer_id == CUSTOMER


def test_production_main_builds_the_oidc_validator(monkeypatch: pytest.MonkeyPatch) -> None:
    oidc_env(monkeypatch, **PROD)
    monkeypatch.setenv("NS_ENV", "prod")
    monkeypatch.setenv("NS_CLOUD", "commercial")
    monkeypatch.setenv("NS_STORE_COSMOS_ACCOUNT", "nsdevaccount")
    app = main.create()
    assert app.state.composition.get("authz").state == "ok", app.state.composition.get("authz")
    config = app.state.authz.authenticator.config
    assert (config.jwks_uri, config.env, config.dev_issuer) == (JWKS_URI, "prod", None)
    assert "k" * 40 not in json.dumps(config.model_dump(mode="json"))


def test_the_graph_group_lookup_is_refused_with_oidc(monkeypatch: pytest.MonkeyPatch) -> None:
    oidc_env(monkeypatch, NS_AUTH_GROUPS_OVERAGE="graph")
    status = compose_oidc().composed.registry.get("authz")
    assert (status.state, status.reason) == ("failed", "groups_overage_provider_unsupported")
