"""PRP-93: a role or group claim in a valid OIDC token grants nothing on the HTTP API.

The application is composed by the production builders with ``NS_AUTH_PROVIDER=oidc``; only the
JWKS answer, the policy and revocation stores, the clock and the audit repository are test seams.
The policy store is empty, so every authority a request could have would come from the token. The
same claims on the MCP server and the realtime gateway are covered in
``services/api/tests/authz_oidc/test_oidc_mcp_and_realtime.py``.
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from functools import cache
from typing import Any, Final

import pytest
import respx
from fastapi import FastAPI
from fastapi.testclient import TestClient
from neurosphere_api.app import create_app
from neurosphere_api.runtime import CompositionOverrides, compose_app
from neurosphere_api.runtime.builders import (
    AUDIT_REPOSITORY,
    BuildContext,
    BuilderSpec,
    default_builders,
)
from neurosphere_core.audit import AuditRepository, InMemoryAuditStore
from neurosphere_core.auth.jwt import DevIssuer
from neurosphere_core.auth.revocation import InMemoryRevocationStore
from neurosphere_core.auth.scope import InMemoryPolicyRepository, PolicyHead
from neurosphere_core.cloud import Settings

from .world import POLICY_VERSION, FakeClock

ISSUER: Final = "https://idp.example.test/realms/neurosphere"
JWKS_URI: Final = f"{ISSUER}/certs"
API: Final = "neurosphere-api"
CUSTOMER: Final = "contoso"
SUBJECT: Final = "synthetic-mallory"
ADMIN_ROUTES: Final = ("/api/v1/admin/system/status", "/api/v1/admin/identity/principals")
ENV: Final = {
    "NS_ENV": "local",
    "NS_AUTH_PROVIDER": "oidc",
    "NS_AUTH_CUSTOMER_ID": CUSTOMER,
    "NS_AUTH_OIDC_ISSUER": ISSUER,
    "NS_AUTH_OIDC_JWKS_URI": JWKS_URI,
    "NS_AUTH_OIDC_AUDIENCES": API,
    "NS_AUTH_OIDC_TENANT_LABEL": "acme",
    "NS_AUTH_OIDC_SUBJECT_CLAIM": "sub",
    "NS_AUTH_OIDC_SCOPES_CLAIM": "scope",
}
_PREFIXES: Final = ("NS_AUTH_", "NS_STORE_", "NS_CORS_", "NS_COSMOS_", "NS_REVOCATION_", "NS_MCP_")

ROLES: Final = ["Admin", "admin", "platform_admin"]
SHAPES: Final[dict[str, tuple[dict[str, str], dict[str, Any]]]] = {
    "roles": ({"NS_AUTH_OIDC_ROLES_CLAIM": "roles"}, {"roles": ROLES}),
    "keycloak": (
        {
            "NS_AUTH_OIDC_ROLES_CLAIM": "realm_access.roles",
            "NS_AUTH_OIDC_GROUPS_CLAIM": "groups",
        },
        {"realm_access": {"roles": ROLES}, "groups": ["/ns-admins"]},
    ),
    "cognito": ({"NS_AUTH_OIDC_GROUPS_CLAIM": "cognito:groups"}, {"cognito:groups": ROLES}),
}


@cache
def _signer() -> DevIssuer:
    """A local RSA key that stands in for the provider's signing key."""
    tenant = "0f1e2d3c-4b5a-4968-8776-a5b4c3d2e1f0"  # DevIssuer needs one; the token has none
    return DevIssuer(Settings(env="local"), tenant_id=tenant, kid="idp-key")


def _stub(name: str, components: Sequence[str]) -> BuilderSpec:
    owned = tuple(components)

    def build(ctx: BuildContext) -> None:
        for component in owned:
            ctx.ok(component)

    return BuilderSpec(f"stub-{name}", owned, build)


def _builders(audit: AuditRepository) -> tuple[BuilderSpec, ...]:
    """The production order; the three Cosmos-backed builders are stubbed ``ok``."""

    def publish(ctx: BuildContext) -> None:
        ctx.publish(AUDIT_REPOSITORY, audit)

    out: list[BuilderSpec] = []
    for spec in default_builders():
        cosmos_backed = spec.name in ("data", "planes", "gateway")
        out.append(_stub(spec.name, spec.components) if cosmos_backed else spec)
        if spec.name == "authz":
            out.append(BuilderSpec("audit-repository", (), publish))
    return tuple(out)


@dataclass
class Deployment:
    app: FastAPI
    clock: FakeClock
    store: InMemoryAuditStore
    audit: AuditRepository

    def bearer(self, **claims: Any) -> dict[str, str]:
        now = int(self.clock.now)
        body = {
            "iss": ISSUER,
            "aud": API,
            "sub": SUBJECT,
            "iat": now,
            "nbf": now,
            "exp": now + 600,
            "scope": "openid",
            **claims,
        }
        return {"Authorization": f"Bearer {_signer().sign(body)}"}

    def scope_hash(self, headers: dict[str, str]) -> str:
        async def derive() -> str:
            state = self.app.state.authz
            claims = await state.authenticator.authenticate(headers["Authorization"])
            derivation = await state.scope_source.derive(claims)
            assert derivation.claim_grants == derivation.assignment_ids == ()
            assert derivation.scope.allowed_domains == ()
            return derivation.scope.scope_hash

        return asyncio.run(derive())

    def denied(self) -> list[Any]:
        chains = sorted({chain for chain, _ in self.store._docs})  # pyright: ignore[reportPrivateUsage]
        records = [r for c in chains for r in asyncio.run(self.audit.read_range(c, limit=100))]
        return [r for r in records if r.kind == "denied"]


@pytest.fixture(params=sorted(SHAPES))
def shaped(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[Deployment, dict[str, Any]]]:
    env, injected = SHAPES[request.param]
    for name in sorted(os.environ):
        if name.startswith(_PREFIXES) or name == "NS_CLOUD":
            monkeypatch.delenv(name, raising=False)
    for name, value in {**ENV, **env}.items():
        monkeypatch.setenv(name, value)
    clock = FakeClock()
    repo = InMemoryPolicyRepository()
    repo.put_head(PolicyHead(customer_id=CUSTOMER, policy_version=POLICY_VERSION))
    store = InMemoryAuditStore()
    audit = AuditRepository(store)
    settings = Settings()
    app = create_app(settings)
    overrides = CompositionOverrides(
        policy_repository=repo, revocation_store=InMemoryRevocationStore(clock=clock), clock=clock
    )
    registry = compose_app(app, settings, overrides, builders=_builders(audit), env_probes=())
    assert registry.get("authz").state == "ok", registry.get("authz")
    with respx.mock(assert_all_called=False) as router:
        router.get(JWKS_URI).respond(200, json=_signer().jwks())
        yield Deployment(app, clock, store, audit), injected


@pytest.mark.parametrize("route", ADMIN_ROUTES)
def test_injected_admin_is_403_and_recorded(
    shaped: tuple[Deployment, dict[str, Any]], route: str
) -> None:
    deployment, injected = shaped
    client = TestClient(deployment.app, raise_server_exceptions=False)
    response = client.get(route, headers=deployment.bearer(**injected))
    assert response.status_code == 403, response.text
    records = deployment.denied()
    assert len(records) == 1
    text = records[0].model_dump_json()
    assert SUBJECT not in text  # the record names the pseudonym, never the subject or the claims
    assert "ns-admins" not in text


def test_injected_claims_do_not_change_the_scope(
    shaped: tuple[Deployment, dict[str, Any]],
) -> None:
    deployment, injected = shaped
    plain = deployment.scope_hash(deployment.bearer())
    assert deployment.scope_hash(deployment.bearer(**injected)) == plain


def test_no_token_is_401_not_403(shaped: tuple[Deployment, dict[str, Any]]) -> None:
    deployment, _ = shaped
    client = TestClient(deployment.app, raise_server_exceptions=False)
    assert client.get(ADMIN_ROUTES[0]).status_code == 401
    assert deployment.denied() == []
