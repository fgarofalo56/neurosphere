"""Compose the API with ``NS_AUTH_PROVIDER=oidc`` (PRP-93). No authenticator override is used: the
builders make the real ``OidcValidator`` and its JWKS request is answered by respx."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from functools import cache
from typing import Any, Final

import pytest
import respx
from authz.authz_helpers import (  # pyright: ignore[reportMissingImports]
    CUSTOMER,
    FINANCE,
    OPERATIONS,
    POLICY_VERSION,
    FakeClock,
    role,
)
from neurosphere_api.runtime import CompositionOverrides
from neurosphere_api.runtime.pseudonym import local_dev_pseudonym_key
from neurosphere_core.auth.jwt import DevIssuer
from neurosphere_core.auth.revocation import InMemoryRevocationStore
from neurosphere_core.auth.scope import (
    InMemoryPolicyRepository,
    PolicyHead,
    PrincipalPolicy,
    PrincipalPseudonymizer,
    Role,
    principal_document_id,
)
from neurosphere_core.auth.scope.pseudonym import PrincipalKind
from neurosphere_core.cloud import CloudName, Settings
from runtime_api.runtime_helpers import (  # pyright: ignore[reportMissingImports]
    Composed,
    builders_with_stubs,
    compose,
)

ISSUER: Final = "https://idp.example.test/realms/neurosphere"
JWKS_URI: Final = f"{ISSUER}/protocol/openid-connect/certs"
API: Final = "neurosphere-api"
LABEL: Final = "acme-workforce"
KNOWN: Final = "Synthetic-Alice"
UNKNOWN: Final = "synthetic-mallory"
KID: Final = "idp-key-1"
#: The MCP SDK also checks ``exp`` against the wall clock.
LIFETIME: Final = 20 * 365 * 86_400

OIDC_ENV: Final[dict[str, str]] = {
    "NS_AUTH_PROVIDER": "oidc",
    "NS_AUTH_CUSTOMER_ID": CUSTOMER,
    "NS_AUTH_OIDC_ISSUER": ISSUER,
    "NS_AUTH_OIDC_JWKS_URI": JWKS_URI,
    "NS_AUTH_OIDC_AUDIENCES": API,
    "NS_AUTH_OIDC_TENANT_LABEL": LABEL,
    "NS_AUTH_OIDC_SUBJECT_CLAIM": "sub",
    "NS_AUTH_OIDC_SCOPES_CLAIM": "scope",
}
#: Admin in every shape a provider may use, with the setting that maps it.
INJECTIONS: Final[dict[str, tuple[dict[str, str], dict[str, Any]]]] = {
    "roles": ({"NS_AUTH_OIDC_ROLES_CLAIM": "roles"}, {"roles": ["Admin", "admin"]}),
    "keycloak": (
        {
            "NS_AUTH_OIDC_ROLES_CLAIM": "realm_access.roles",
            "NS_AUTH_OIDC_GROUPS_CLAIM": "groups",
        },
        {"realm_access": {"roles": ["Admin", "admin"]}, "groups": ["/ns-admins"]},
    ),
    "cognito": (
        {"NS_AUTH_OIDC_GROUPS_CLAIM": "cognito:groups"},
        {"cognito:groups": ["Admin", "admin"]},
    ),
}


def oidc_env(monkeypatch: pytest.MonkeyPatch, **changes: str | None) -> None:
    for name, value in {**OIDC_ENV, **changes}.items():
        if value is None:
            monkeypatch.delenv(name, raising=False)
        else:
            monkeypatch.setenv(name, value)


@cache
def signer(kid: str) -> DevIssuer:
    """A local RSA key that stands in for the provider's signing key."""
    return DevIssuer(
        Settings(env="local"), tenant_id="0f1e2d3c-4b5a-4968-8776-a5b4c3d2e1f0", kid=kid
    )


def token(clock: FakeClock, subject: str = KNOWN, *, kid: str = KID, **claims: Any) -> str:
    now = int(clock.now)
    body: dict[str, Any] = {
        "iss": ISSUER,
        "aud": API,
        "sub": subject,
        "iat": now,
        "nbf": now,
        "exp": now + LIFETIME,
        **claims,
    }
    return signer(kid).sign({k: v for k, v in body.items() if v is not None})


def principal_id(subject: str, kind: PrincipalKind = "user") -> str:
    return PrincipalPseudonymizer(local_dev_pseudonym_key()).principal_id(
        cloud=CloudName.COMMERCIAL,
        customer_id=CUSTOMER,
        tenant_id=LABEL,
        object_id=subject,
        kind=kind,
    )


def policy_repository() -> InMemoryPolicyRepository:
    """Only ``KNOWN`` has a policy: finance analyst."""
    repo = InMemoryPolicyRepository()
    repo.put_head(PolicyHead(customer_id=CUSTOMER, policy_version=POLICY_VERSION))
    known = principal_id(KNOWN)
    repo.put_principal(
        PrincipalPolicy(
            id=principal_document_id(known),
            customer_id=CUSTOMER,
            principal_id=known,
            domain_memberships=(FINANCE, OPERATIONS),
            role_assignments=(role(Role.ANALYST, FINANCE),),
        )
    )
    return repo


def overrides(clock: FakeClock, **extra: Any) -> CompositionOverrides:
    return CompositionOverrides(
        policy_repository=policy_repository(),
        revocation_store=InMemoryRevocationStore(),
        clock=clock,
        **extra,
    )


@contextmanager
def provider() -> Iterator[Any]:
    """The pinned JWKS endpoint; any other outgoing request fails the test."""
    with respx.mock(assert_all_called=False) as router:
        yield router.get(JWKS_URI).respond(200, json=signer(KID).jwks())


@dataclass
class OidcApp:
    composed: Composed

    @property
    def clock(self) -> FakeClock:
        return self.composed.clock

    def bearer(self, subject: str = KNOWN, **claims: Any) -> dict[str, str]:
        return {"Authorization": f"Bearer {token(self.clock, subject, **claims)}"}


def compose_oidc(settings: Settings | None = None) -> OidcApp:
    clock = FakeClock()
    return OidcApp(
        compose(overrides(clock), builders=builders_with_stubs(), clock=clock, settings=settings)
    )
