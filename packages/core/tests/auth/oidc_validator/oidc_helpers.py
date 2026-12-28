"""A generic OIDC issuer for tests: local RSA keys behind a fake JWKS fetcher, no network."""

from __future__ import annotations

from typing import Any

from neurosphere_core.auth.jwt import JwksCache
from neurosphere_core.auth.oidc import (
    OidcIssuerConfig,
    OidcSettings,
    OidcValidator,
    load_oidc_config,
)

from ..jwt.jwt_helpers import T0, FakeClock, FakeFetcher, settings, signer

ISSUER = "https://idp.example.test/realms/neurosphere"
JWKS_URI = f"{ISSUER}/protocol/openid-connect/certs"
API = "neurosphere-api"
LABEL = "acme-workforce"
SUBJECT = "Synthetic-Subject-1"
KID = "idp-key-1"

BASE: dict[str, Any] = {
    "issuer": ISSUER,
    "jwks_uri": JWKS_URI,
    "audiences": API,
    "tenant_label": LABEL,
    "subject_claim": "sub",
}


def without(*names: str, **overrides: Any) -> dict[str, Any]:
    return {k: v for k, v in {**BASE, **overrides}.items() if k not in names}


def config(env: str = "prod", **overrides: Any) -> OidcIssuerConfig:
    """``BASE`` plus ``overrides`` through the real settings path; ``None`` removes a value."""
    values = {k: v for k, v in {**BASE, **overrides}.items() if v is not None}
    return load_oidc_config(settings(env), OidcSettings(**values))


def claims(**overrides: Any) -> dict[str, Any]:
    """A good token body; an override of ``None`` removes the claim."""
    body: dict[str, Any] = {
        "iss": ISSUER,
        "aud": API,
        "sub": SUBJECT,
        "iat": int(T0),
        "nbf": int(T0),
        "exp": int(T0) + 300,
    }
    body.update(overrides)
    return {k: v for k, v in body.items() if v is not None}


def token(*, kid: str = KID, headers: dict[str, Any] | None = None, **overrides: Any) -> str:
    return signer(kid).sign(claims(**overrides), headers=headers)


def make(
    cfg: OidcIssuerConfig | None = None, *, jwks: Any = None, **overrides: Any
) -> tuple[OidcValidator, FakeFetcher, FakeClock]:
    cfg = cfg or config(**overrides)
    clock = FakeClock()
    fetcher = FakeFetcher(cfg.jwks_uri, jwks or signer(KID).jwks())
    cache = JwksCache(fetcher, clock=clock, ttl_seconds=3600, min_refresh_interval_seconds=300)
    return OidcValidator(cfg, cache, clock=clock), fetcher, clock
