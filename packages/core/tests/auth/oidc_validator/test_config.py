"""PRP-93 item 2: the OIDC configuration fails closed, each refusal with its own reason code."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from neurosphere_core.auth.jwt.config import DEV_ISSUER_BASE
from neurosphere_core.auth.oidc import (
    CONFIG_REASONS,
    ClaimMap,
    OidcIssuerConfig,
    OidcSettings,
    load_oidc_config,
)
from neurosphere_core.auth.oidc.describe import PROFILES, describe, load_profile, main
from neurosphere_core.cloud import CloudName
from neurosphere_core.errors import InvalidSchemaError
from pydantic import ValidationError

from ..jwt.jwt_helpers import settings
from .oidc_helpers import BASE, ISSUER, JWKS_URI, LABEL, config, without

DEV = f"{DEV_ISSUER_BASE}/realms/x"
CLIENT_MODE: dict[str, Any] = {
    "audience_mode": "client_id",
    "audiences": "",
    "client_ids": "web-client",
    "client_id_claim": "client_id",
}

REFUSALS: list[tuple[str, dict[str, Any], str]] = [
    ("no_issuer", without("issuer"), "oidc_issuer_missing"),
    ("blank_issuer", without(issuer="  "), "oidc_issuer_missing"),
    ("no_jwks_uri", without("jwks_uri"), "oidc_jwks_uri_missing"),
    ("no_audiences", without("audiences"), "oidc_audiences_missing"),
    ("only_commas_as_audiences", without(audiences=" , "), "oidc_audiences_missing"),
    ("no_client_ids", without(**{**CLIENT_MODE, "client_ids": ""}), "oidc_client_ids_missing"),
    (
        "no_client_id_claim",
        without(**{**CLIENT_MODE, "client_id_claim": ""}),
        "oidc_client_id_claim_missing",
    ),
    ("no_tenant_label", without("tenant_label"), "oidc_tenant_label_missing"),
    ("no_subject_claim", without("subject_claim"), "oidc_subject_claim_missing"),
    ("tenant_label_upper_case", without(tenant_label="Acme"), "oidc_tenant_label_invalid"),
    ("tenant_label_with_colon", without(tenant_label="a:b"), "oidc_tenant_label_invalid"),
    # issuer
    (
        "http_issuer",
        without(issuer="http://idp.example.test/r", jwks_uri="http://idp.example.test/r/k"),
        "oidc_issuer_not_https",
    ),
    ("issuer_with_query", without(issuer=f"{ISSUER}?x=1"), "oidc_issuer_invalid"),
    ("issuer_with_userinfo", without(issuer="https://a@idp.example.test/"), "oidc_issuer_invalid"),
    ("issuer_upper_case_host", without(issuer="https://IDP.example.test/"), "oidc_issuer_invalid"),
    ("issuer_trailing_dot", without(issuer="https://idp.example.test./x"), "oidc_issuer_invalid"),
    ("issuer_with_newline", without(issuer="https://idp.exa\nmple.test/"), "oidc_issuer_invalid"),
    (
        "issuer_is_entra",
        without(
            issuer="https://login.microsoftonline.com/common/v2.0",
            jwks_uri="https://login.microsoftonline.com/common/discovery/v2.0/keys",
        ),
        "oidc_issuer_is_entra",
    ),
    (
        "issuer_is_government_entra",
        without(
            issuer="https://login.microsoftonline.us/x/v2.0",
            jwks_uri="https://login.microsoftonline.us/x/keys",
        ),
        "oidc_issuer_is_entra",
    ),
    # JWKS URI
    (
        "http_jwks",
        without(jwks_uri=JWKS_URI.replace("https", "http")),
        "oidc_jwks_uri_not_https",
    ),
    (
        "jwks_on_another_host",
        without(jwks_uri="https://keys.example.test/k"),
        "oidc_jwks_origin_mismatch",
    ),
    (
        "jwks_host_with_issuer_as_prefix",
        without(jwks_uri="https://idp.example.test.evil.example/k"),
        "oidc_jwks_origin_mismatch",
    ),
    (
        "jwks_host_with_issuer_as_suffix",
        without(jwks_uri="https://evil-idp.example.test/k"),
        "oidc_jwks_origin_mismatch",
    ),
    (
        "jwks_on_another_port",
        without(jwks_uri="https://idp.example.test:8443/k"),
        "oidc_jwks_origin_mismatch",
    ),
    (
        "allowed_origin_does_not_cover_other_hosts",
        without(
            jwks_uri="https://other.example.test/k",
            jwks_allowed_origin="https://keys.example.test",
        ),
        "oidc_jwks_origin_mismatch",
    ),
    (
        "allowed_origin_with_path",
        without(jwks_allowed_origin="https://keys.example.test/k"),
        "oidc_jwks_allowed_origin_invalid",
    ),
    (
        "allowed_origin_http",
        without(jwks_allowed_origin="http://keys.example.test"),
        "oidc_jwks_allowed_origin_invalid",
    ),
    (
        "allowed_origin_wildcard",
        without(jwks_allowed_origin="https://*.example.test"),
        "oidc_jwks_allowed_origin_invalid",
    ),
    ("jwks_without_path", without(jwks_uri="https://idp.example.test"), "oidc_jwks_uri_invalid"),
    # audience
    ("wildcard_audience", without(audiences="*"), "oidc_audience_invalid"),
    ("wildcard_in_audience", without(audiences="api,ns-*"), "oidc_audience_invalid"),
    (
        "wildcard_client_id",
        without(**{**CLIENT_MODE, "client_ids": "*"}),
        "oidc_audience_invalid",
    ),
    (
        "audiences_in_client_id_mode",
        without(**{**CLIENT_MODE, "audiences": "api"}),
        "oidc_audience_mode_conflict",
    ),
    ("client_ids_in_aud_mode", without(client_ids="web"), "oidc_audience_mode_conflict"),
    ("unknown_audience_mode", without(audience_mode="any"), "oidc_config_invalid"),
    # claim map
    ("three_segment_path", without(roles_claim="a.b.c"), "oidc_claim_path_invalid"),
    ("empty_path_segment", without(roles_claim="realm_access."), "oidc_claim_path_invalid"),
    ("json_pointer_path", without(subject_claim="/sub"), "oidc_claim_path_invalid"),
    ("required_claim_no_value", without(required_claims="typ"), "oidc_required_claims_invalid"),
    ("required_claim_bad_name", without(required_claims="a b=c"), "oidc_claim_path_invalid"),
    (
        "required_claim_twice",
        without(required_claims="typ=Bearer,typ=ID"),
        "oidc_required_claims_invalid",
    ),
    (
        "identity_type_without_values",
        without(identity_type_claim="kind"),
        "oidc_identity_type_incomplete",
    ),
    (
        "app_values_without_claim",
        without(app_identity_values="app"),
        "oidc_identity_type_incomplete",
    ),
    ("leeway_too_long", without(leeway_seconds=301), "oidc_config_invalid"),
    # dev issuer
    ("dev_issuer", without(issuer=DEV, jwks_uri=f"{DEV}/keys"), "oidc_dev_issuer_outside_local"),
    (
        "dev_issuer_behind_foreign_keys",
        without(
            issuer=DEV,
            jwks_uri="https://keys.example.test/k",
            jwks_allowed_origin="https://keys.example.test",
        ),
        "oidc_dev_issuer_outside_local",
    ),
    (
        "dev_keys_for_another_issuer",
        without(jwks_uri=f"{DEV}/keys", jwks_allowed_origin=DEV_ISSUER_BASE),
        "oidc_dev_issuer_outside_local",
    ),
]


@pytest.mark.parametrize(
    ("values", "reason"), [r[1:] for r in REFUSALS], ids=[r[0] for r in REFUSALS]
)
def test_configuration_is_refused(values: dict[str, Any], reason: str) -> None:
    with pytest.raises(InvalidSchemaError) as info:
        load_oidc_config(settings("prod"), OidcSettings(**values))
    assert info.value.reason == reason
    assert reason in CONFIG_REASONS
    text = f"{info.value} {info.value.errors}"
    for value in values.values():
        if isinstance(value, str) and len(value) > 4:
            assert value not in text


@pytest.mark.parametrize("env", ["dev", "test", "staging", "prod"])
def test_dev_issuer_is_refused_in_every_environment_but_local(env: str) -> None:
    values = without(issuer=DEV, jwks_uri=f"{DEV}/keys")
    with pytest.raises(InvalidSchemaError) as info:
        load_oidc_config(settings(env), OidcSettings(**values))
    assert info.value.reason == "oidc_dev_issuer_outside_local"


@pytest.mark.parametrize("env", ["dev", "test", "staging", "prod"])
def test_http_issuer_is_local_only(env: str) -> None:
    local = {"issuer": "http://127.0.0.1:28080/r", "jwks_uri": "http://127.0.0.1:28080/r/certs"}
    assert config("local", **local).issuer == local["issuer"]
    with pytest.raises(InvalidSchemaError) as info:
        config(env, **local)
    assert info.value.reason == "oidc_issuer_not_https"


def test_https_issuer_never_takes_http_keys_even_locally() -> None:
    with pytest.raises(InvalidSchemaError) as info:
        config("local", jwks_uri=JWKS_URI.replace("https", "http"))
    assert info.value.reason == "oidc_jwks_uri_not_https"


@pytest.mark.parametrize("env", ["local", "prod"])
def test_government_is_refused(env: str) -> None:
    with pytest.raises(InvalidSchemaError) as info:
        load_oidc_config(settings(env, CloudName.GOVERNMENT), OidcSettings(**BASE))
    assert info.value.reason == "oidc_government_unsupported"


def test_the_model_refuses_what_the_loader_refuses() -> None:
    good = config().model_dump()
    for change in (
        {"cloud": CloudName.GOVERNMENT},
        {"audiences": ("*",)},
        {"jwks_uri": "https://evil.example/k"},
        {"issuer": DEV},
    ):
        with pytest.raises(ValidationError):
            OidcIssuerConfig(**{**good, **change})


def test_settings_are_read_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    env = {
        "ISSUER": ISSUER,
        "JWKS_URI": "https://keys.example.test/k",
        "JWKS_ALLOWED_ORIGIN": "https://keys.example.test",
        "AUDIENCES": "neurosphere-api, second",
        "TENANT_LABEL": LABEL,
        "TENANT_CLAIM": "org",
        "SUBJECT_CLAIM": "sub",
        "ROLES_CLAIM": "realm_access.roles",
        "GROUPS_CLAIM": "cognito:groups",
        "IDENTITY_TYPE_CLAIM": "kind",
        "APP_IDENTITY_VALUES": "app,service",
        "REQUIRED_CLAIMS": "typ=Bearer,realm_access.level=2",
        "REQUIRE_NBF": "false",
        "LEEWAY_SECONDS": "30",
        "SCOPES_CLAIM": "",
    }
    for name, value in env.items():
        monkeypatch.setenv(f"NS_AUTH_OIDC_{name}", value)
    cfg = load_oidc_config(settings("prod"))
    assert cfg.claims == ClaimMap(
        subject=("sub",),
        tenant=("org",),
        roles=("realm_access", "roles"),
        groups=("cognito:groups",),
        identity_type=("kind",),
    )
    assert cfg.accepted_audiences == ("neurosphere-api", "second")
    assert cfg.required_claims == ((("typ",), "Bearer"), (("realm_access", "level"), "2"))
    assert (cfg.require_nbf, cfg.leeway_seconds, cfg.tenant_id) == (False, 30, LABEL)
    assert cfg.dev_issuer is None


def test_for_audiences_rebinds_and_validates_again() -> None:
    assert config().for_audiences(("mcp",)).accepted_audiences == ("mcp",)
    by_client = config(**CLIENT_MODE).for_audiences(("mcp-client",))
    assert by_client.client_ids == ("mcp-client",)
    assert by_client.audiences == ()
    with pytest.raises(InvalidSchemaError) as info:
        config().for_audiences(("*",))
    assert info.value.reason == "oidc_audience_invalid"


@pytest.mark.parametrize("profile", PROFILES)
def test_profiles_give_a_valid_configuration(profile: str) -> None:
    preset = load_profile(profile)
    assert preset["unverified"], "a profile must say what was not observed"
    values = {k.lower(): v for k, v in preset["settings"].items()}
    accepted = "client_ids" if values["audience_mode"] == "client_id" else "audiences"
    cfg = config(**{"audiences": None, **values, accepted: "neurosphere"})
    assert cfg.accepted_audiences == ("neurosphere",)
    assert cfg.require_nbf is False


def test_cognito_profile_stays_unverified() -> None:
    notes = " ".join(load_profile("cognito")["unverified"])
    assert "client_id" in notes
    assert "token_use" in notes


def test_describe_prints_reviewable_settings(tmp_path: Path, capsys: Any) -> None:
    saved = tmp_path / "openid-configuration.json"
    saved.write_text(json.dumps({"issuer": ISSUER, "jwks_uri": JWKS_URI}), encoding="utf-8")
    assert main([str(saved), "--profile", "keycloak"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert "NS_AUTH_PROVIDER=oidc" in lines
    assert f"NS_AUTH_OIDC_ISSUER={ISSUER}" in lines
    assert "NS_AUTH_OIDC_ROLES_CLAIM=realm_access.roles" in lines
    assert any(line.startswith("# UNVERIFIED") for line in lines)


def test_describe_refuses_an_unusable_document(tmp_path: Path, capsys: Any) -> None:
    saved = tmp_path / "d.json"
    saved.write_text("[]", encoding="utf-8")
    assert main([str(saved)]) == 1
    assert "error:" in capsys.readouterr().err
    with pytest.raises(ValueError, match="RS256"):
        describe(
            {
                "issuer": ISSUER,
                "jwks_uri": JWKS_URI,
                "id_token_signing_alg_values_supported": ["ES256"],
            }
        )
    with pytest.raises(ValueError, match="jwks_uri"):
        describe({"issuer": ISSUER})
