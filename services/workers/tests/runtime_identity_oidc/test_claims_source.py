"""PRP-93 item 4: the worker's own identity on an OIDC deployment."""

from __future__ import annotations

import os
from typing import Any

import pytest
from neurosphere_core.auth.scope import PrincipalPseudonymizer
from neurosphere_core.cloud import CloudName, Settings
from neurosphere_workers.runtime import identity
from neurosphere_workers.runtime.identity import (
    EnvClaimsSource,
    build_identity,
    build_policy_stack,
    resolve_pseudonym_key,
)
from neurosphere_workers.runtime.roles import RoleConfigError
from neurosphere_workers.runtime.settings import AuthSettings, StoreSettings, WorkerSettings

ISSUER = "https://idp.example.test/realms/neurosphere"
LABEL = "acme-workforce"
SUBJECT = "1269d4c9-195d-4005-8b30-355905bc0b12"
TENANT = "0f1e2d3c-4b5a-4968-8776-a5b4c3d2e1f0"
OIDC = {
    "NS_AUTH_PROVIDER": "oidc",
    "NS_AUTH_OIDC_ISSUER": ISSUER,
    "NS_AUTH_OIDC_JWKS_URI": f"{ISSUER}/certs",
    "NS_AUTH_OIDC_AUDIENCES": "neurosphere-api",
    "NS_AUTH_OIDC_TENANT_LABEL": LABEL,
    "NS_AUTH_OIDC_SUBJECT_CLAIM": "sub",
}
LOCAL = Settings(env="local")


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in sorted(os.environ):
        if name.startswith(("NS_AUTH_", "NS_WORKER_", "NS_STORE_", "NS_REVOCATION_")):
            monkeypatch.delenv(name, raising=False)


@pytest.fixture
def oidc(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    for name, value in OIDC.items():
        monkeypatch.setenv(name, value)
    return monkeypatch


class _Backends:
    """Stands in for the document-store backends; nothing here reads a store."""

    def port(self, *_: Any, **__: Any) -> tuple[object, object]:
        return object(), object()


def _stack(monkeypatch: pytest.MonkeyPatch, tenant_id: str | None) -> identity.PolicyStack:
    monkeypatch.setattr(identity, "select_worker_backends", lambda _settings: _Backends())
    return build_policy_stack(
        LOCAL, cosmos=None, auth=AuthSettings(), store=StoreSettings(), tenant_id=tenant_id
    )


@pytest.mark.usefixtures("oidc")
async def test_worker_claims_carry_the_oidc_issuer_and_label() -> None:
    claims = await EnvClaimsSource(LOCAL, tenant_id=LABEL, object_id=SUBJECT).claims()
    assert (claims.issuer_kind, claims.issuer, claims.tenant_id) == ("oidc", ISSUER, LABEL)
    assert (claims.object_id, claims.identity_type) == (SUBJECT, "app")
    assert claims.token_version is None
    assert claims.roles == claims.groups == ()


async def test_entra_claims_are_unchanged() -> None:
    claims = await EnvClaimsSource(LOCAL, tenant_id=TENANT, object_id=SUBJECT).claims()
    assert claims.issuer_kind == "entra"
    assert claims.issuer == f"https://login.microsoftonline.com/{TENANT}/v2.0"
    assert (claims.tenant_id, claims.token_version) == (TENANT, "2.0")


@pytest.mark.parametrize("tenant", [None, "not-a-guid", TENANT])
async def test_identity_binds_to_the_label_and_ignores_the_tenant_id(
    oidc: pytest.MonkeyPatch, tenant: str | None
) -> None:
    stack = _stack(oidc, tenant)
    assert (stack.tenant_id, stack.provider) == (LABEL, "oidc")
    worker = build_identity(
        LOCAL, stack=stack, worker=WorkerSettings(object_id=SUBJECT), customer_id="synthco"
    )
    config = worker.deriver.config
    assert (config.provider, config.tenant_id) == ("oidc", LABEL)


@pytest.mark.usefixtures("oidc")
async def test_principal_id_uses_label_and_subject() -> None:
    """The API side of the same id is ``services/api/tests/authz_oidc/test_oidc_builder.py``."""
    claims = await EnvClaimsSource(LOCAL, tenant_id=LABEL, object_id=SUBJECT).claims()
    pseudonymizer = PrincipalPseudonymizer(resolve_pseudonym_key(AuthSettings(), env="local"))
    ids = {
        pseudonymizer.principal_id(
            cloud=CloudName.COMMERCIAL,
            customer_id="synthco",
            tenant_id=tenant,
            object_id=subject,
            kind="service_principal",
        )
        for tenant, subject in ((claims.tenant_id, claims.object_id), (LABEL, SUBJECT))
    }
    (principal_id,) = ids
    assert principal_id.startswith("commercial:synthco:entra:principal:p-")


@pytest.mark.parametrize(
    ("missing", "reason"),
    [
        ("ISSUER", "oidc_issuer_missing"),
        ("JWKS_URI", "oidc_jwks_uri_missing"),
        ("AUDIENCES", "oidc_audiences_missing"),
        ("TENANT_LABEL", "oidc_tenant_label_missing"),
        ("SUBJECT_CLAIM", "oidc_subject_claim_missing"),
    ],
)
def test_incomplete_configuration_fails_the_role(
    oidc: pytest.MonkeyPatch, missing: str, reason: str
) -> None:
    oidc.delenv(f"NS_AUTH_OIDC_{missing}")
    with pytest.raises(RoleConfigError) as stack_error:
        _stack(oidc, TENANT)
    with pytest.raises(RoleConfigError) as claims_error:
        EnvClaimsSource(LOCAL, tenant_id=TENANT, object_id=SUBJECT)
    assert stack_error.value.reason == claims_error.value.reason == reason


@pytest.mark.usefixtures("oidc")
def test_government_is_refused() -> None:
    settings = Settings(env="local", cloud=CloudName.GOVERNMENT)
    with pytest.raises(RoleConfigError) as info:
        EnvClaimsSource(settings, tenant_id=LABEL, object_id=SUBJECT)
    assert info.value.reason == "oidc_government_unsupported"


@pytest.mark.parametrize(
    ("tenant", "reason"), [(None, "tenant_id_missing"), ("acme", "tenant_id_invalid")]
)
def test_entra_still_needs_a_guid(
    monkeypatch: pytest.MonkeyPatch, tenant: str | None, reason: str
) -> None:
    with pytest.raises(RoleConfigError) as info:
        _stack(monkeypatch, tenant)
    assert info.value.reason == reason
