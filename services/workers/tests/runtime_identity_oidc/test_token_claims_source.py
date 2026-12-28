"""#131: with ``NS_WORKER_IDENTITY_AUDIENCE`` the worker proves its identity with a real token."""

from __future__ import annotations

import time
import uuid
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from neurosphere_core.auth.jwt import JwtConfig
from neurosphere_core.auth.jwt.dev_issuer import DevIssuer
from neurosphere_core.cloud import Settings
from neurosphere_core.errors import (
    DependencyTransientError,
    ForbiddenError,
    NeuroSphereError,
    UnauthorizedError,
)
from neurosphere_workers.runtime.identity import (
    EnvClaimsSource,
    TokenClaimsSource,
    _claims_source,
)
from neurosphere_workers.runtime.roles import RoleConfigError
from neurosphere_workers.runtime.settings import WorkerSettings

# Fixed: they appear in test ids, which every xdist worker must build alike.
TENANT = "0f1e2d3c-4b5a-4968-8776-a5b4c3d2e1f0"
OBJECT = "6c1d2e3f-4a5b-4c6d-8e7f-90a1b2c3d4e5"
AUDIENCE = "7d2e3f4a-5b6c-4d7e-9f80-a1b2c3d4e5f6"
CANARY = "zcanaryz" + uuid.uuid4().hex


@pytest.fixture
def issuer() -> DevIssuer:
    return DevIssuer(Settings(env="local"), tenant_id=TENANT)


def _token(issuer: DevIssuer, **changes: Any) -> str:
    now = int(time.time())
    claims = {
        "iss": issuer.trust().issuer,
        "aud": AUDIENCE,
        "tid": TENANT,
        "oid": OBJECT,
        "sub": OBJECT,
        "ver": "2.0",
        "idtyp": "app",
        "iat": now - 10,
        "nbf": now - 10,
        "exp": now + 600,
        **changes,
    }
    return issuer.sign({k: v for k, v in claims.items() if v is not None})


def _source(issuer: DevIssuer, answer: str | Exception, asked: list[tuple[str, str]]) -> Any:
    async def fetch(login_host: str, scope: str) -> str:
        asked.append((login_host, scope))
        if isinstance(answer, Exception):
            raise answer
        return answer

    config = JwtConfig.from_settings(
        Settings(env="local"), tenant_id=TENANT, audiences=(AUDIENCE,), dev_issuer=issuer.trust()
    )

    def refuse(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(503)

    return TokenClaimsSource(
        config,
        login_host="login.microsoftonline.com",
        audience=AUDIENCE,
        object_id=OBJECT,
        fetch=fetch,
        transport=httpx.MockTransport(refuse),
    )


async def test_a_validated_token_of_the_configured_identity(issuer: DevIssuer) -> None:
    asked: list[tuple[str, str]] = []
    claims = await _source(issuer, _token(issuer), asked).claims()
    assert (claims.tenant_id, claims.object_id, claims.identity_type) == (TENANT, OBJECT, "app")
    assert asked == [("login.microsoftonline.com", f"{AUDIENCE}/.default")]


@pytest.mark.parametrize(
    ("changes", "error"),
    [
        ({"oid": str(uuid.uuid4())}, ForbiddenError),
        ({"idtyp": "user"}, ForbiddenError),
        ({"aud": str(uuid.uuid4())}, UnauthorizedError),
        ({"tid": str(uuid.uuid4())}, UnauthorizedError),
        ({"exp": int(time.time()) - 3600}, UnauthorizedError),
        ({"iss": "https://login.microsoftonline.com/common/v2.0"}, UnauthorizedError),
    ],
    ids=["object", "user", "audience", "tenant", "expired", "issuer"],
)
async def test_any_other_token_denies(
    issuer: DevIssuer, changes: dict[str, Any], error: type[NeuroSphereError]
) -> None:
    token = _token(issuer, **changes)
    with pytest.raises(error) as caught:
        await _source(issuer, token, []).claims()
    assert token not in f"{caught.value!r} {vars(caught.value)}"


async def test_a_token_of_another_signer_denies(issuer: DevIssuer) -> None:
    kid = issuer.jwks()["keys"][0]["kid"]  # the trusted key id, another private key
    other = DevIssuer(Settings(env="local"), tenant_id=TENANT, kid=kid)
    with pytest.raises(UnauthorizedError):
        await _source(issuer, _token(other), []).claims()


async def test_no_token_is_transient_and_says_nothing(
    issuer: DevIssuer, caplog: pytest.LogCaptureFixture
) -> None:
    with pytest.raises(DependencyTransientError) as caught:
        await _source(issuer, RuntimeError(CANARY), []).claims()
    assert caught.value.reason == "worker_identity_unavailable"
    assert caught.value.__context__ is None and CANARY not in caplog.text


def _stack(provider: str = "entra") -> Any:
    return SimpleNamespace(tenant_id=TENANT, provider=provider)


def test_the_check_is_off_unless_configured(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NS_WORKER_IDENTITY_AUDIENCE", raising=False)
    settings = Settings()
    assert type(_claims_source(settings, _stack(), WorkerSettings(), OBJECT)) is EnvClaimsSource
    monkeypatch.setenv("NS_WORKER_IDENTITY_AUDIENCE", AUDIENCE)
    assert type(_claims_source(settings, _stack(), WorkerSettings(), OBJECT)) is TokenClaimsSource


@pytest.mark.parametrize(
    ("audience", "provider", "platform", "reason"),
    [
        ("api://neurosphere", "entra", "azure", "worker_identity_audience_invalid"),
        (AUDIENCE, "oidc", "azure", "worker_identity_audience_unsupported"),
        (AUDIENCE, "entra", "aws", "worker_identity_audience_unsupported"),
    ],
)
def test_a_configuration_it_cannot_check_stops_the_role(
    audience: str, provider: str, platform: str, reason: str
) -> None:
    settings = Settings.model_validate({"platform": platform})
    worker = WorkerSettings(identity_audience=audience)
    with pytest.raises(RoleConfigError) as caught:
        _claims_source(settings, _stack(provider), worker, OBJECT)
    assert caught.value.reason == reason
