"""PRP-93 item 3: every refusal of the OIDC validator is 401 with its own reason code."""

from __future__ import annotations

import json
import logging
from typing import Any

import httpx
import pytest
import respx
from jwt import PyJWS
from neurosphere_core.auth.jwt import JwksCache
from neurosphere_core.auth.jwt.validator import MAX_TOKEN_LENGTH
from neurosphere_core.auth.oidc import OidcValidator, create_oidc_validator
from neurosphere_core.errors import DependencyTransientError, InvalidSchemaError, UnauthorizedError

from ..jwt.jwt_helpers import T0, FakeClock, FakeFetcher, signer
from .oidc_helpers import API, ISSUER, JWKS_URI, KID, LABEL, SUBJECT, claims, config, make, token

LEEWAY = 60
FULL_MAP: dict[str, Any] = {
    "tenant_claim": "org",
    "roles_claim": "realm_access.roles",
    "groups_claim": "groups",
    "scopes_claim": "scope",
    "client_id_claim": "azp",
    "identity_type_claim": "kind",
    "app_identity_values": "app",
    "required_claims": "typ=Bearer",
}
FULL: dict[str, Any] = {
    "org": LABEL,
    "realm_access": {"roles": ["Admin"]},
    "groups": ["/ns-admins"],
    "scope": "openid mcp.invoke",
    "azp": "ns-web",
    "kind": "user",
    "typ": "Bearer",
}

# (case, configuration overrides, claim overrides, reason)
REFUSALS: list[tuple[str, dict[str, Any], dict[str, Any], str]] = [
    ("issuer_missing", {}, {"iss": None}, "missing_claim"),
    ("issuer_other", {}, {"iss": "https://other.example.test/"}, "wrong_issuer"),
    ("issuer_trailing_slash", {}, {"iss": f"{ISSUER}/"}, "wrong_issuer"),
    ("issuer_other_case", {}, {"iss": ISSUER.upper()}, "wrong_issuer"),
    ("audience_missing", {}, {"aud": None}, "missing_claim"),
    ("audience_other", {}, {"aud": "account"}, "wrong_audience"),
    ("audience_other_case", {}, {"aud": API.upper()}, "wrong_audience"),
    ("audience_list_without_ours", {}, {"aud": ["account", "x"]}, "wrong_audience"),
    ("audience_empty_list", {}, {"aud": []}, "wrong_audience"),
    ("audience_not_strings", {}, {"aud": [API, 7]}, "malformed_token"),
    ("audience_object", {}, {"aud": {"a": API}}, "malformed_token"),
    (
        "audience_ambiguous",
        {"audiences": f"{API},second"},
        {"aud": [API, "second"]},
        "ambiguous_audience",
    ),
    ("expired", {}, {"exp": int(T0) - LEEWAY}, "token_expired"),
    ("not_yet_valid", {}, {"nbf": int(T0) + LEEWAY + 1}, "token_not_yet_valid"),
    ("issued_in_future", {}, {"iat": int(T0) + LEEWAY + 1}, "token_not_yet_valid"),
    ("exp_missing", {}, {"exp": None}, "missing_claim"),
    ("nbf_missing", {}, {"nbf": None}, "missing_claim"),
    ("iat_missing", {}, {"iat": None}, "missing_claim"),
    ("exp_string", {}, {"exp": "4102444800"}, "malformed_token"),
    ("exp_bool", {}, {"exp": True}, "malformed_token"),
    ("exp_huge", {}, {"exp": 10**30}, "malformed_token"),
    ("exp_missing_with_nbf_waived", {"require_nbf": False}, {"exp": None}, "missing_claim"),
    (
        "iat_missing_with_nbf_waived",
        {"require_nbf": False},
        {"nbf": None, "iat": None},
        "missing_claim",
    ),
    (
        "future_nbf_with_nbf_waived",
        {"require_nbf": False},
        {"nbf": int(T0) + LEEWAY + 1},
        "token_not_yet_valid",
    ),
    ("bad_nbf_with_nbf_waived", {"require_nbf": False}, {"nbf": "0"}, "malformed_token"),
    ("subject_missing", {}, {"sub": None}, "missing_claim"),
    ("subject_number", {}, {"sub": 42}, "malformed_token"),
    ("subject_list", {}, {"sub": [SUBJECT]}, "malformed_token"),
    ("subject_empty", {}, {"sub": ""}, "malformed_token"),
    ("subject_padded", {}, {"sub": f" {SUBJECT}"}, "malformed_token"),
    ("subject_control_character", {}, {"sub": "a\x00b"}, "malformed_token"),
    ("subject_too_long", {}, {"sub": "s" * 129}, "malformed_token"),
    ("mapped_subject_missing", {"subject_claim": "uid"}, {}, "missing_claim"),
    ("tenant_missing", {"tenant_claim": "org"}, {}, "missing_claim"),
    ("tenant_other", {"tenant_claim": "org"}, {"org": "globex"}, "wrong_tenant"),
    ("tenant_other_case", {"tenant_claim": "org"}, {"org": LABEL.upper()}, "wrong_tenant"),
    ("tenant_as_list", {"tenant_claim": "org"}, {"org": [LABEL]}, "wrong_tenant"),
    ("required_missing", {"required_claims": "token_use=access"}, {}, "missing_claim"),
    (
        "required_other",
        {"required_claims": "token_use=access"},
        {"token_use": "id"},
        "claim_mismatch",
    ),
    ("required_not_string", {"required_claims": "level=1"}, {"level": 1}, "claim_mismatch"),
    ("roles_string", {"roles_claim": "roles"}, {"roles": "Admin"}, "malformed_token"),
    ("roles_mixed", {"roles_claim": "roles"}, {"roles": ["Admin", 7]}, "malformed_token"),
    ("roles_object", {"roles_claim": "roles"}, {"roles": {"0": "Admin"}}, "malformed_token"),
    (
        "groups_string",
        {"groups_claim": "cognito:groups"},
        {"cognito:groups": "g"},
        "malformed_token",
    ),
    ("groups_too_many", {"groups_claim": "groups"}, {"groups": ["g"] * 257}, "malformed_token"),
    (
        "nested_parent_not_object",
        {"roles_claim": "realm_access.roles"},
        {"realm_access": ["Admin"]},
        "malformed_token",
    ),
    (
        "nested_not_list",
        {"roles_claim": "realm_access.roles"},
        {"realm_access": {"roles": "Admin"}},
        "malformed_token",
    ),
    (
        "nested_ambiguous",
        {"roles_claim": "realm_access.roles"},
        {"realm_access": {"roles": []}, "realm_access.roles": ["Admin"]},
        "ambiguous_claim",
    ),
    ("scopes_number", {"scopes_claim": "scope"}, {"scope": 7}, "malformed_token"),
    ("client_app_number", {"client_id_claim": "azp"}, {"azp": 7}, "malformed_token"),
    (
        "identity_type_missing",
        {"identity_type_claim": "kind", "app_identity_values": "app"},
        {},
        "missing_claim",
    ),
    (
        "identity_type_number",
        {"identity_type_claim": "kind", "app_identity_values": "app"},
        {"kind": 1},
        "malformed_token",
    ),
]

CLIENT_MODE: dict[str, Any] = {
    "audiences": None,
    "audience_mode": "client_id",
    "client_id_claim": "client_id",
    "client_ids": "web-client",
}
CLIENT_REFUSALS: list[tuple[str, dict[str, Any], str]] = [
    ("absent_aud_and_wrong_client", {"aud": None, "client_id": "other"}, "wrong_client"),
    ("absent_aud_and_no_client", {"aud": None}, "missing_claim"),
    ("client_not_string", {"aud": None, "client_id": ["web-client"]}, "malformed_token"),
    ("aud_names_another_api", {"client_id": "web-client"}, "wrong_audience"),
]


async def _refused(validator: OidcValidator, raw: str) -> UnauthorizedError:
    with pytest.raises(UnauthorizedError) as info:
        await validator.validate(raw)
    assert info.value.status == 401
    return info.value


@pytest.mark.parametrize(
    ("cfg", "overrides", "reason"), [r[1:] for r in REFUSALS], ids=[r[0] for r in REFUSALS]
)
async def test_token_is_refused(
    cfg: dict[str, Any], overrides: dict[str, Any], reason: str, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    validator, _, _ = make(**cfg)
    raw = token(**overrides)
    error = await _refused(validator, raw)
    assert error.reason == reason
    body = error.to_problem_details("corr-1").model_dump_json()
    for text in (body, str(error), caplog.text):
        assert raw not in text
        assert SUBJECT not in text
        assert ISSUER not in text


@pytest.mark.parametrize(
    ("overrides", "reason"), [r[1:] for r in CLIENT_REFUSALS], ids=[r[0] for r in CLIENT_REFUSALS]
)
async def test_client_id_mode_refuses(overrides: dict[str, Any], reason: str) -> None:
    validator, _, _ = make(**CLIENT_MODE)
    assert (await _refused(validator, token(**overrides))).reason == reason


async def test_client_id_mode_accepts_a_listed_client_without_aud() -> None:
    validator, _, _ = make(**CLIENT_MODE)
    claims = await validator.validate(token(aud=None, client_id="web-client"))
    assert (claims.audience, claims.client_app_id) == ("web-client", "web-client")


@pytest.mark.parametrize(
    ("raw", "reason"),
    [
        (None, "missing_token"),
        ("", "missing_token"),
        ("abc", "malformed_token"),
        ("a.b.c.d", "malformed_token"),
        ("bm90LWpzb24.e30.c2ln", "malformed_token"),
        ("a" * MAX_TOKEN_LENGTH + ".b.c", "malformed_token"),
    ],
    ids=["none", "empty", "one_segment", "four_segments", "header_not_json", "oversize"],
)
async def test_shape_is_checked_first(raw: str | None, reason: str) -> None:
    validator, fetcher, _ = make()
    with pytest.raises(UnauthorizedError) as info:
        await validator.validate(raw)
    assert info.value.reason == reason
    assert fetcher.calls == 0


async def test_issuer_as_list_is_refused() -> None:
    # PyJWT refuses to encode this shape, so the payload is signed as raw bytes.
    key = signer(KID)._private_key  # pyright: ignore[reportPrivateUsage]
    body = json.dumps(claims(iss=[ISSUER])).encode()
    raw = PyJWS().encode(body, key, algorithm="RS256", headers={"kid": KID})
    validator, _, _ = make()
    assert (await _refused(validator, raw)).reason == "wrong_issuer"


async def test_only_the_authorization_header_scheme_bearer_is_read() -> None:
    validator, _, _ = make()
    assert (await validator.authenticate(f"Bearer {token()}")).issuer_kind == "oidc"
    for header, reason in ((None, "missing_token"), (f"Basic {token()}", "invalid_scheme")):
        with pytest.raises(UnauthorizedError) as info:
            await validator.authenticate(header)
        assert info.value.reason == reason


async def test_good_token_becomes_oidc_claims() -> None:
    validator, _, _ = make(**FULL_MAP)
    claims = await validator.validate(token(**FULL, aud=["account", API]))
    assert claims.model_dump(mode="json") == {
        "issuer_kind": "oidc",
        "cloud": "commercial",
        "issuer": ISSUER,
        "audience": API,
        "tenant_id": LABEL,
        "object_id": SUBJECT,
        "subject": SUBJECT,
        "token_version": None,
        "issued_at": "2027-01-15T08:00:00Z",
        "not_before": "2027-01-15T08:00:00Z",
        "expires_at": "2027-01-15T08:05:00Z",
        "client_app_id": "ns-web",
        "identity_type": "user",
        "roles": ["Admin"],
        "scopes": ["openid", "mcp.invoke"],
        "groups": ["/ns-admins"],
        "groups_overage": False,
    }


async def test_app_identity_and_absent_lists() -> None:
    validator, _, _ = make(**FULL_MAP)
    body = {**FULL, "kind": "app", "realm_access": None, "groups": None, "scope": ["a", "b"]}
    claims = await validator.validate(token(**body))
    assert claims.identity_type == "app"
    assert (claims.roles, claims.groups, claims.scopes) == ((), (), ("a", "b"))


async def test_unmapped_claims_are_not_copied() -> None:
    validator, _, _ = make()
    claims = await validator.validate(token(**FULL, roles=["Admin"]))
    assert (claims.roles, claims.groups, claims.scopes) == ((), (), ())
    assert (claims.client_app_id, claims.identity_type) == (None, None)


async def test_subject_keeps_its_case() -> None:
    validator, _, _ = make()
    assert (await validator.validate(token(sub="Alice"))).object_id == "Alice"
    assert (await validator.validate(token(sub="alice"))).object_id == "alice"


async def test_absent_nbf_needs_the_explicit_setting() -> None:
    validator, _, _ = make(require_nbf=False)
    claims = await validator.validate(token(nbf=None))
    assert claims.not_before == claims.issued_at


async def test_key_location_in_the_token_is_never_followed() -> None:
    cfg = config()
    evil = "https://evil.example/keys"
    headers = {"jku": evil, "x5u": evil, "jwk": signer("attacker").jwks()["keys"][0], "kid": KID}
    with respx.mock(assert_all_called=False) as router:
        pinned = router.get(JWKS_URI).respond(200, json=signer(KID).jwks())
        other = router.get(evil).respond(200, json=signer("attacker").jwks())
        async with httpx.AsyncClient() as client:
            validator = create_oidc_validator(cfg, client, clock=FakeClock())
            forged = token(kid="attacker", headers=headers, jwks_uri=evil)
            assert (await _refused(validator, forged)).reason == "invalid_signature"
            assert (await validator.validate(token())).issuer_kind == "oidc"
    assert (pinned.call_count, other.call_count) == (1, 0)


async def test_unknown_kid_costs_one_refresh_per_interval() -> None:
    validator, fetcher, clock = make()
    await validator.validate(token())
    clock.advance(300)
    for n in range(20):
        raw = signer("rotated").sign({}, headers={"kid": f"random-{n}"})
        assert (await _refused(validator, raw)).reason == "unknown_kid"
    assert fetcher.calls == 2


async def test_unreachable_keys_fail_closed_as_unavailable() -> None:
    validator, fetcher, _ = make()
    fetcher.error = DependencyTransientError("down", reason="jwks_unavailable")
    with pytest.raises(DependencyTransientError):
        await validator.validate(token())


def test_validator_refuses_another_key_source() -> None:
    cache = JwksCache(FakeFetcher("https://evil.example/k", {}), clock=FakeClock())
    with pytest.raises(InvalidSchemaError):
        OidcValidator(config(), cache)
