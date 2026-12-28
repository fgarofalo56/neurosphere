"""PRP-93 item 4: the scope deriver is bound to one provider and one tenant value."""

from __future__ import annotations

from typing import Any

import pytest
from neurosphere_core.auth.jwt import VerifiedClaims
from neurosphere_core.auth.scope import (
    InMemoryPolicyRepository,
    PrincipalPseudonymizer,
    PseudonymKey,
    ScopeDerivationConfig,
    ScopeDeriver,
    parse_claim_role_mapping,
)
from neurosphere_core.auth.scope.revocation_hook import NoRevocationCheck
from neurosphere_core.cloud import CloudName
from neurosphere_core.errors import UnauthorizedError
from pydantic import ValidationError

from ..jwt.jwt_helpers import T0, TENANT, entra_claims, make_validator, signer
from .oidc_helpers import LABEL, make, token

KEY = PseudonymKey(b"c" * 32, reference="https://ns-test-kv.vault.azure.net/secrets/canary")


def _config(provider: str, tenant: str) -> ScopeDerivationConfig:
    return ScopeDerivationConfig(
        cloud=CloudName.COMMERCIAL,
        provider=provider,  # pyright: ignore[reportArgumentType]
        tenant_id=tenant,
        customer_id="synthco",
    )


def _deriver(provider: str, tenant: str, **extra: Any) -> ScopeDeriver:
    return ScopeDeriver(
        _config(provider, tenant),
        policy_repository=InMemoryPolicyRepository(),
        pseudonymizer=PrincipalPseudonymizer(KEY),
        revocation_checker=NoRevocationCheck(),
        clock=lambda: T0,
        **extra,
    )


async def _oidc_claims(label: str = LABEL) -> VerifiedClaims:
    return await make(tenant_label=label)[0].validate(token())


async def _entra_claims() -> VerifiedClaims:
    return await make_validator()[0].validate(signer().sign(entra_claims()))


def test_entra_still_requires_a_guid() -> None:
    assert (
        ScopeDerivationConfig(
            cloud=CloudName.COMMERCIAL, tenant_id=TENANT, customer_id="synthco"
        ).provider
        == "entra"
    )
    with pytest.raises(ValidationError):
        _config("entra", LABEL)


@pytest.mark.parametrize("label", ["", "Acme", "a:b", "a" * 129])
def test_oidc_requires_a_label(label: str) -> None:
    assert _config("oidc", LABEL).tenant_id == LABEL
    with pytest.raises(ValidationError):
        _config("oidc", label)


async def test_each_provider_refuses_the_other_kind() -> None:
    # The label equals the Entra tenant on purpose: only the issuer kind tells them apart.
    for provider, claims in (
        ("entra", await _oidc_claims(TENANT)),
        ("oidc", await _entra_claims()),
    ):
        with pytest.raises(UnauthorizedError) as info:
            await _deriver(provider, TENANT).derive(claims)
        assert info.value.reason == "issuer_kind"


async def test_another_label_is_refused() -> None:
    with pytest.raises(UnauthorizedError) as info:
        await _deriver("oidc", "globex").derive(await _oidc_claims())
    assert info.value.reason == "tenant"


def test_a_claim_role_mapping_needs_entra() -> None:
    entry = (
        '{"id":"a","claim":"roles","value":"Admin","role":"admin","domains":"all",'
        '"customer_control":true}'
    )
    mapping = parse_claim_role_mapping(
        f'{{"tenant_id":"{TENANT}","audience":"api","entries":[{entry}]}}'
    )
    with pytest.raises(ValueError, match="entra provider"):
        _deriver("oidc", TENANT, claim_mapping=mapping)
