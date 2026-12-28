"""PRP-93: recorded provider metadata and token layouts, signed here with local keys.

* ``keycloak``: discovery members and token claims observed on 2026-12-28 from the container of
  ``infra/compose/portable/keycloak.yml`` (host name replaced, ids synthetic).
* ``cognito``: built from public documentation. UNVERIFIED: no real user pool was used.
* ``customer``: a plain IdP with URL-shaped issuer, a scope list and a tenant claim.
"""

from __future__ import annotations

from typing import Any

import pytest
from neurosphere_core.auth.oidc import OidcIssuerConfig, OidcSettings, load_oidc_config
from neurosphere_core.auth.oidc.describe import describe, load_profile
from neurosphere_core.errors import UnauthorizedError

from ..jwt.jwt_helpers import T0, settings, signer
from .oidc_helpers import KID, LABEL, make

TIMES = {"iat": int(T0), "exp": int(T0) + 300}

KEYCLOAK = {
    "issuer": "https://sso.example.test/realms/neurosphere",
    "jwks_uri": "https://sso.example.test/realms/neurosphere/protocol/openid-connect/certs",
    "id_token_signing_alg_values_supported": ["PS384", "ES256", "RS256", "HS256"],
}
KEYCLOAK_ACCESS: dict[str, Any] = {
    **TIMES,
    "iss": KEYCLOAK["issuer"],
    "aud": "neurosphere-api",
    "sub": "d1e8e601-4054-4dc2-852e-45dada1ca882",
    "typ": "Bearer",
    "azp": "ns-web",
    "realm_access": {"roles": ["Admin"]},
    "scope": "openid email profile",
    "groups": ["/ns-admins"],
    "preferred_username": "synthetic-mallory",
}
COGNITO = {
    "issuer": "https://cognito-idp.us-east-1.amazonaws.com/us-east-1_SYNTHETIC",
    "jwks_uri": (
        "https://cognito-idp.us-east-1.amazonaws.com/us-east-1_SYNTHETIC/.well-known/jwks.json"
    ),
    "id_token_signing_alg_values_supported": ["RS256"],
}
COGNITO_ACCESS: dict[str, Any] = {
    **TIMES,
    "iss": COGNITO["issuer"],
    "sub": "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee",
    "client_id": "synthetic-web-client",
    "token_use": "access",
    "scope": "openid",
    "cognito:groups": ["Admin"],
    "username": "synthetic-mallory",
}


def _from_profile(document: dict[str, Any], profile: str, **extra: str) -> OidcIssuerConfig:
    """Through ``describe``, as an operator does it, then the real loader."""
    prefix = "NS_AUTH_OIDC_"
    values: dict[str, Any] = {}
    for line in describe(document, profile):
        name, _, value = line.partition("=")
        if name.startswith(prefix):
            values[name.removeprefix(prefix).lower()] = value
    values.update(tenant_label=LABEL, **extra)
    return load_oidc_config(settings("prod"), OidcSettings(**values))


def _sign(body: dict[str, Any], **overrides: Any) -> str:
    merged = {**body, **overrides}
    return signer(KID).sign({k: v for k, v in merged.items() if v is not None})


async def test_keycloak_access_token() -> None:
    validator, _, _ = make(_from_profile(KEYCLOAK, "keycloak", audiences="neurosphere-api"))
    claims = await validator.validate(_sign(KEYCLOAK_ACCESS))
    assert claims.object_id == KEYCLOAK_ACCESS["sub"]
    assert (claims.roles, claims.groups) == (("Admin",), ("/ns-admins",))
    assert claims.client_app_id == "ns-web"


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        ({"typ": "ID", "aud": "neurosphere-api"}, "claim_mismatch"),
        ({"aud": "ns-web"}, "wrong_audience"),
        ({"aud": None}, "missing_claim"),
        ({"sub": None}, "missing_claim"),
        ({"realm_access": {"roles": "Admin"}}, "malformed_token"),
    ],
    ids=["id_token", "client_audience", "no_audience", "no_subject", "roles_string"],
)
async def test_keycloak_refusals(overrides: dict[str, Any], reason: str) -> None:
    validator, _, _ = make(_from_profile(KEYCLOAK, "keycloak", audiences="neurosphere-api"))
    with pytest.raises(UnauthorizedError) as info:
        await validator.validate(_sign(KEYCLOAK_ACCESS, **overrides))
    assert info.value.reason == reason


async def test_cognito_access_token() -> None:
    validator, _, _ = make(_from_profile(COGNITO, "cognito", client_ids="synthetic-web-client"))
    claims = await validator.validate(_sign(COGNITO_ACCESS))
    assert (claims.audience, claims.groups) == ("synthetic-web-client", ("Admin",))


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        ({"token_use": "id"}, "claim_mismatch"),
        ({"token_use": None}, "missing_claim"),
        ({"client_id": "another-client"}, "wrong_client"),
        ({"client_id": None}, "missing_claim"),
        ({"aud": "synthetic-web-client"}, "wrong_audience"),  # the shape of an id token
    ],
    ids=["id_token", "no_token_use", "other_client", "no_client", "aud_present"],
)
async def test_cognito_refusals(overrides: dict[str, Any], reason: str) -> None:
    validator, _, _ = make(_from_profile(COGNITO, "cognito", client_ids="synthetic-web-client"))
    with pytest.raises(UnauthorizedError) as info:
        await validator.validate(_sign(COGNITO_ACCESS, **overrides))
    assert info.value.reason == reason


async def test_customer_idp_with_tenant_claim_and_scope_list() -> None:
    issuer = "https://login.customer.example/"
    cfg = load_oidc_config(
        settings("prod"),
        OidcSettings(
            issuer=issuer,
            jwks_uri="https://keys.customer.example/v1/keys",
            jwks_allowed_origin="https://keys.customer.example",
            audiences=("api://neurosphere",),
            tenant_label="customer",
            tenant_claim="org.name",
            subject_claim="uid",
            scopes_claim="scp",
        ),
    )
    validator, _, _ = make(cfg)
    body = {
        **TIMES,
        "nbf": int(T0),
        "iss": issuer,
        "aud": ["api://neurosphere"],
        "uid": "u-1",
        "org": {"name": "customer"},
        "scp": ["mcp.invoke"],
    }
    claims = await validator.validate(_sign(body))
    assert (claims.object_id, claims.tenant_id) == ("u-1", "customer")
    assert claims.scopes == ("mcp.invoke",)


def test_only_observed_facts_lost_their_mark() -> None:
    assert "Observed on" in load_profile("keycloak")["evidence"]
    assert "No real user pool" in load_profile("cognito")["evidence"]
