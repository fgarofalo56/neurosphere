"""Issue #742: huge ``exp`` values are 401 on both validators; misspelled settings are refused."""

from __future__ import annotations

import os
from typing import Any

import pytest
from neurosphere_core.auth.oidc import load_oidc_config
from neurosphere_core.cloud import CloudName
from neurosphere_core.errors import InvalidSchemaError, UnauthorizedError

from ..jwt.jwt_helpers import entra_claims, make_validator, settings, signer
from .oidc_helpers import API, ISSUER, JWKS_URI, LABEL, config, make, token

#: ``math.isfinite`` raises ``OverflowError`` for it: it does not fit a float.
HUGE = 10**400
ENV = {
    "NS_AUTH_OIDC_ISSUER": ISSUER,
    "NS_AUTH_OIDC_JWKS_URI": JWKS_URI,
    "NS_AUTH_OIDC_AUDIENCES": API,
    "NS_AUTH_OIDC_TENANT_LABEL": LABEL,
    "NS_AUTH_OIDC_SUBJECT_CLAIM": "sub",
}


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in sorted(os.environ):
        if name.upper().startswith("NS_AUTH_"):
            monkeypatch.delenv(name, raising=False)
    for name, value in ENV.items():
        monkeypatch.setenv(name, value)


@pytest.mark.parametrize("claim", ["exp", "iat", "nbf"])
@pytest.mark.parametrize("value", [HUGE, -HUGE], ids=["positive", "negative"])
async def test_a_number_beyond_float_range_is_401_on_both_validators(
    claim: str, value: int
) -> None:
    entra, *_ = make_validator(CloudName.COMMERCIAL)
    with pytest.raises(UnauthorizedError) as refused:
        await entra.validate(signer().sign({**entra_claims(), claim: value}))
    assert (refused.value.status, refused.value.reason) == (401, "malformed_token")

    oidc, *_ = make()
    overrides: dict[str, Any] = {claim: value}
    with pytest.raises(UnauthorizedError) as refused:
        await oidc.validate(token(**overrides))
    assert (refused.value.status, refused.value.reason) == (401, "malformed_token")


@pytest.mark.parametrize(
    "name",
    ["NS_AUTH_OIDC_REQUIRED_CLAIM", "NS_AUTH_OIDC_TENENT_CLAIM", "ns_auth_oidc_tenant_claims"],
)
def test_a_misspelled_setting_is_refused_without_repeating_it(
    monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    monkeypatch.setenv(name, "canary-value")
    with pytest.raises(InvalidSchemaError) as refused:
        load_oidc_config(settings("prod"))
    assert refused.value.reason == "oidc_unknown_setting"
    text = f"{refused.value} {refused.value.errors}"
    assert "canary-value" not in text
    assert name not in text


def test_known_names_load_in_any_case(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ns_auth_oidc_require_nbf", "false")
    monkeypatch.setenv("NS_AUTH_OTHER", "not an OIDC name")
    assert load_oidc_config(settings("prod")) == config(require_nbf=False)
