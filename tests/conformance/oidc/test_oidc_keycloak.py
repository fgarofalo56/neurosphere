"""PRP-93 item 5: the same OIDC checks on tokens issued by the Keycloak container.

``python scripts/portable/run_conformance.py --backend keycloak``
"""

from __future__ import annotations

import pytest
from neurosphere_core.auth.oidc.describe import describe
from oidc_conformance_support import (
    CHECKS,
    FixtureIssuer,
    Harness,
    KeycloakIssuer,
    body_of,
    keycloak_issuer,
)

pytestmark = pytest.mark.portable


@pytest.fixture(scope="module")
def keycloak() -> KeycloakIssuer:
    return keycloak_issuer()


@pytest.mark.parametrize("name", sorted(CHECKS))
async def test_keycloak(name: str, keycloak: KeycloakIssuer) -> None:
    await CHECKS[name](Harness(keycloak))


def test_describe_prints_the_issuer_and_keys_of_the_live_realm(keycloak: KeycloakIssuer) -> None:
    lines = describe(keycloak.discovery(), "keycloak")
    assert f"NS_AUTH_OIDC_ISSUER={keycloak.issuer}" in lines
    assert f"NS_AUTH_OIDC_JWKS_URI={keycloak.jwks_uri}" in lines


@pytest.mark.parametrize("kind", ["user", "admin", "app", "no_subject", "other_audience"])
def test_the_recorded_layout_is_still_the_real_one(kind: str, keycloak: KeycloakIssuer) -> None:
    """Every claim the profile reads has the same presence and type as in the fixture."""
    read = ("aud", "sub", "typ", "azp", "scope", "exp", "iat", "nbf", "realm_access")
    real, recorded = body_of(getattr(keycloak, kind)()), body_of(getattr(FixtureIssuer(), kind)())
    assert {k: type(real.get(k)) for k in read} == {k: type(recorded.get(k)) for k in read}
