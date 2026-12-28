"""The OIDC conformance checks and the two issuers they run on (PRP-93 item 5).

* ``FixtureIssuer``: tokens with the claim layout recorded from Keycloak, signed by local keys.
* ``KeycloakIssuer``: tokens issued by the container of ``infra/compose/portable/keycloak.yml``.

Both give the same kinds of raw token; the validator is always built from the shipped
``keycloak`` claim profile, so a run on the container also proves that profile.

``NS_PORTABLE_KEYCLOAK_PORT`` points at another local port. Without Keycloak the tests skip,
unless ``NS_PORTABLE_KEYCLOAK_REQUIRED=1``: then they fail, so CI can never pass by skipping.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from collections.abc import Awaitable, Callable
from functools import cache
from typing import Any, Final, Protocol

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from neurosphere_core.auth.jwt import DevIssuer, HttpJwksFetcher, JwksCache, VerifiedClaims
from neurosphere_core.auth.jwt.jwks import parse_jwks
from neurosphere_core.auth.oidc import (
    OidcIssuerConfig,
    OidcSettings,
    OidcValidator,
    load_oidc_config,
)
from neurosphere_core.auth.oidc.describe import load_profile
from neurosphere_core.auth.scope import (
    InMemoryPolicyRepository,
    PrincipalPseudonymizer,
    PseudonymKey,
    ScopeDerivationConfig,
    ScopeDeriver,
)
from neurosphere_core.auth.scope.revocation_hook import NoRevocationCheck
from neurosphere_core.cloud import CloudName, Settings
from neurosphere_core.errors import UnauthorizedError

LABEL: Final = "conformance"
API: Final = "neurosphere-api"
_START: Final = "docker compose -f infra/compose/portable/keycloak.yml up -d --wait"


class Issuer(Protocol):
    issuer: str
    jwks_uri: str

    def jwks(self) -> dict[str, Any]: ...

    def user(self) -> str:
        """An access token of a person with the harmless ``Viewer`` role."""
        ...

    def admin(self) -> str:
        """An access token of a person with an ``Admin`` role and an admin group."""
        ...

    def app(self) -> str:
        """An access token of a service account."""
        ...

    def id_token(self) -> str: ...

    def other_audience(self) -> str: ...

    def other_issuer(self) -> str:
        """Signed by the same key under another issuer string."""
        ...

    def no_subject(self) -> str: ...


# -- the fixture issuer ------------------------------------------------------------------------


@cache
def _key(kid: str) -> DevIssuer:
    tenant = "0f1e2d3c-4b5a-4968-8776-a5b4c3d2e1f0"  # DevIssuer needs one; no token carries it
    return DevIssuer(Settings(env="local"), tenant_id=tenant, kid=kid)


class FixtureIssuer:
    issuer = "http://127.0.0.1:28080/realms/neurosphere"
    jwks_uri = f"{issuer}/protocol/openid-connect/certs"

    def jwks(self) -> dict[str, Any]:
        return _key("fixture").jwks()

    def _token(self, **changes: Any) -> str:
        now = int(time.time())
        body: dict[str, Any] = {
            "exp": now + 300,
            "iat": now,
            "iss": self.issuer,
            "aud": API,
            "sub": "c7d99df3-bcd5-4168-88c0-ca6561c081f3",
            "typ": "Bearer",
            "azp": "ns-web",
            "realm_access": {"roles": ["Viewer"]},
            "scope": "openid email profile",
            "ns_identity_type": "user",
            "groups": [],
            **changes,
        }
        return _key("fixture").sign({k: v for k, v in body.items() if v is not None})

    def user(self) -> str:
        return self._token()

    def admin(self) -> str:
        return self._token(realm_access={"roles": ["Admin"]}, groups=["/ns-admins"])

    def app(self) -> str:
        return self._token(ns_identity_type="app", azp="ns-worker", realm_access=None, groups=None)

    def id_token(self) -> str:
        return self._token(typ="ID", aud="ns-web", realm_access=None, groups=None)

    def other_audience(self) -> str:
        return self._token(aud=None, azp="ns-other-app")

    def other_issuer(self) -> str:
        return self._token(iss=self.issuer.replace("127.0.0.1", "localhost"))

    def no_subject(self) -> str:
        return self._token(sub=None)


# -- Keycloak ----------------------------------------------------------------------------------


class KeycloakIssuer:
    """The container's realm. ``prepare`` gives its accounts random credentials, once per run."""

    def __init__(self, port: int) -> None:
        self._base = f"http://{{host}}:{port}"
        self.issuer = self._realm("127.0.0.1")
        self.jwks_uri = f"{self.issuer}/protocol/openid-connect/certs"
        self._user_login = secrets.token_urlsafe(16)
        self._worker_login = ""

    def _realm(self, host: str) -> str:
        return f"{self._base.format(host=host)}/realms/neurosphere"

    def discovery(self) -> dict[str, Any]:
        response = httpx.get(f"{self.issuer}/.well-known/openid-configuration", timeout=10)
        return response.raise_for_status().json()

    def jwks(self) -> dict[str, Any]:
        return httpx.get(self.jwks_uri, timeout=10).raise_for_status().json()

    def prepare(self) -> None:
        base = self._base.format(host="127.0.0.1")
        admin = os.environ.get("NS_PORTABLE_KEYCLOAK_ADMIN") or "admin"
        form = {"grant_type": "password", "client_id": "admin-cli", "username": admin}
        form["password"] = os.environ.get("NS_PORTABLE_KEYCLOAK_ADMIN_PASSWORD") or admin
        login = httpx.post(
            f"{base}/realms/master/protocol/openid-connect/token", data=form, timeout=10
        )
        bearer = {"Authorization": f"Bearer {login.raise_for_status().json()['access_token']}"}
        with httpx.Client(
            base_url=f"{base}/admin/realms/neurosphere", headers=bearer, timeout=10
        ) as api:
            for name in ("synthetic-alice", "synthetic-mallory"):
                query = {"username": name, "exact": "true"}
                (user,) = api.get("/users", params=query).raise_for_status().json()
                login_change = {"type": "password", "temporary": False, "value": self._user_login}
                api.put(f"/users/{user['id']}/reset-password", json=login_change).raise_for_status()
            (client,) = (
                api.get("/clients", params={"clientId": "ns-worker"}).raise_for_status().json()
            )
            generated = api.post(f"/clients/{client['id']}/client-secret").raise_for_status()
            self._worker_login = generated.json()["value"]

    def _grant(self, client: str, user: str | None, *, host: str = "127.0.0.1") -> dict[str, str]:
        form = {"client_id": client, "scope": "openid"}
        if user is None:
            form |= {"grant_type": "client_credentials", "client_secret": self._worker_login}
        else:
            form |= {"grant_type": "password", "username": user, "password": self._user_login}
        url = f"{self._realm(host)}/protocol/openid-connect/token"
        return httpx.post(url, data=form, timeout=10).raise_for_status().json()

    def user(self) -> str:
        return self._grant("ns-web", "synthetic-alice")["access_token"]

    def admin(self) -> str:
        return self._grant("ns-web", "synthetic-mallory")["access_token"]

    def app(self) -> str:
        return self._grant("ns-worker", None)["access_token"]

    def id_token(self) -> str:
        return self._grant("ns-web", "synthetic-alice")["id_token"]

    def other_audience(self) -> str:
        return self._grant("ns-other-app", "synthetic-alice")["access_token"]

    def other_issuer(self) -> str:
        return self._grant("ns-web", "synthetic-alice", host="localhost")["access_token"]

    def no_subject(self) -> str:
        return self._grant("ns-no-subject", "synthetic-alice")["access_token"]


def keycloak_issuer() -> KeycloakIssuer:
    port = int(os.environ.get("NS_PORTABLE_KEYCLOAK_PORT") or "28080")
    issuer = KeycloakIssuer(port)
    problem = ""
    try:
        issuer.discovery()
    except httpx.HTTPError:
        problem = f"no Keycloak realm at 127.0.0.1:{port}; start it with: {_START}"
    if problem:
        if os.environ.get("NS_PORTABLE_KEYCLOAK_REQUIRED", "0") not in ("", "0", "false"):
            pytest.fail(problem, pytrace=False)
        pytest.skip(problem)
    issuer.prepare()
    return issuer


# -- the validator under test ------------------------------------------------------------------


def issuer_config(issuer: Issuer) -> OidcIssuerConfig:
    profile = {k.lower(): v for k, v in load_profile("keycloak")["settings"].items()}
    oidc = OidcSettings(
        **profile,
        issuer=issuer.issuer,
        jwks_uri=issuer.jwks_uri,
        audiences=(API,),
        tenant_label=LABEL,
        identity_type_claim="ns_identity_type",
        app_identity_values=("app",),
    )
    return load_oidc_config(Settings(env="local"), oidc)


class _Response:
    status_code = 200

    def __init__(self, document: dict[str, Any]) -> None:
        self.content = json.dumps(document).encode()


class _Client:
    """The JWKS request of the validator, answered by the issuer under test."""

    def __init__(self, issuer: Issuer) -> None:
        self._issuer = issuer

    async def get(self, url: str, *, timeout: float, follow_redirects: bool) -> _Response:  # noqa: ASYNC109
        assert url == self._issuer.jwks_uri
        assert not follow_redirects
        return _Response(self._issuer.jwks())


class Harness:
    """One issuer and one validator class (the shipped one, or a broken twin)."""

    def __init__(self, issuer: Issuer, validator: type[OidcValidator] = OidcValidator) -> None:
        self.issuer = issuer
        self._validator = validator

    def validator(self, *, later_by: float = 0) -> OidcValidator:
        config = issuer_config(self.issuer)

        def clock() -> float:
            return time.time() + later_by

        fetcher = HttpJwksFetcher(_Client(self.issuer), config.jwks_uri, allow_http=True)
        return self._validator(config, JwksCache(fetcher, clock=clock), clock=clock)

    async def accept(self, raw: str) -> VerifiedClaims:
        return await self.validator().validate(raw)

    async def refuse(self, raw: str, reason: str, *, later_by: float = 0) -> None:
        try:
            await self.validator(later_by=later_by).validate(raw)
        except UnauthorizedError as exc:
            assert exc.reason == reason, f"refused with {exc.reason}, expected {reason}"
            return
        raise AssertionError(f"the token was accepted, expected {reason}")


# -- checks ------------------------------------------------------------------------------------


async def good_token(h: Harness) -> None:
    claims = await h.accept(h.issuer.user())
    assert claims.issuer_kind == "oidc"
    assert (claims.issuer, claims.audience, claims.tenant_id) == (h.issuer.issuer, API, LABEL)
    assert claims.object_id
    assert (claims.client_app_id, claims.identity_type) == ("ns-web", "user")
    assert claims.roles == ("Viewer",)
    assert "openid" in claims.scopes


async def service_account(h: Harness) -> None:
    claims = await h.accept(h.issuer.app())
    assert (claims.identity_type, claims.client_app_id) == ("app", "ns-worker")


async def same_subject_every_time(h: Harness) -> None:
    first, second = await h.accept(h.issuer.user()), await h.accept(h.issuer.user())
    assert first.object_id == second.object_id


async def wrong_issuer(h: Harness) -> None:
    await h.refuse(h.issuer.other_issuer(), "wrong_issuer")


async def wrong_audience(h: Harness) -> None:
    raw = h.issuer.other_audience()
    # This provider leaves ``aud`` out when no mapper names an API.
    await h.refuse(raw, "missing_claim" if "aud" not in body_of(raw) else "wrong_audience")
    await h.refuse(h.issuer.id_token(), "wrong_audience")


async def algorithm_confusion(h: Harness) -> None:
    head, body, _ = h.issuer.user().split(".")
    kid = json.loads(_unb64(head))["kid"]
    unsigned = _b64(json.dumps({"alg": "none", "kid": kid}).encode())
    await h.refuse(f"{unsigned}.{body}.", "disallowed_algorithm")
    public = parse_jwks(h.issuer.jwks())[kid].key.public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    signing_input = f"{_b64(json.dumps({'alg': 'HS256', 'kid': kid}).encode())}.{body}"
    mac = hmac.new(public, signing_input.encode(), hashlib.sha256).digest()
    await h.refuse(f"{signing_input}.{_b64(mac)}", "disallowed_algorithm")


async def altered_body(h: Harness) -> None:
    head, _, signature = h.issuer.user().split(".")
    _, admin_body, _ = h.issuer.admin().split(".")
    await h.refuse(f"{head}.{admin_body}.{signature}", "invalid_signature")


async def expired(h: Harness) -> None:
    await h.refuse(h.issuer.user(), "token_expired", later_by=3600)


async def missing_subject(h: Harness) -> None:
    await h.refuse(h.issuer.no_subject(), "missing_claim")


async def role_claim_injection(h: Harness) -> None:
    claims = await h.accept(h.issuer.admin())
    assert (claims.roles, claims.groups) == (("Admin",), ("/ns-admins",))
    deriver = ScopeDeriver(
        ScopeDerivationConfig(
            cloud=CloudName.COMMERCIAL, provider="oidc", tenant_id=LABEL, customer_id="synthco"
        ),
        policy_repository=InMemoryPolicyRepository(),
        pseudonymizer=PrincipalPseudonymizer(
            PseudonymKey(b"c" * 32, reference="https://ns-test-kv.vault.azure.net/secrets/canary")
        ),
        revocation_checker=NoRevocationCheck(),
    )
    derivation = await deriver.derive(claims)
    assert derivation.scope.allowed_domains == ()
    assert derivation.assignment_ids == derivation.grant_ids == derivation.claim_grants == ()


CHECKS: Final[dict[str, Callable[[Harness], Awaitable[None]]]] = {
    check.__name__: check
    for check in (
        good_token,
        service_account,
        same_subject_every_time,
        wrong_issuer,
        wrong_audience,
        algorithm_confusion,
        altered_body,
        expired,
        missing_subject,
        role_claim_injection,
    )
}


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def body_of(raw: str) -> dict[str, Any]:
    return json.loads(_unb64(raw.split(".")[1]))
