"""Golden test of the Entra path (PRP-93 item 1): every decision, reason code and claim is pinned.

The table was written against the validator as it was BEFORE the generic OIDC provider existed. A
change here is a change of the Entra contract, never a side effect of the OIDC branch: do not
edit an expectation to make an OIDC change pass.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from neurosphere_core.auth.jwt import JwtConfig, entra_issuers
from neurosphere_core.auth.jwt.config import dev_issuer_for
from neurosphere_core.cloud import CloudName
from neurosphere_core.errors import UnauthorizedError

from .jwt_helpers import (
    AUDIENCE,
    ENTRA_KID,
    OBJECT_ID,
    OTHER_TENANT,
    T0,
    TENANT,
    entra_claims,
    hs256_with_public_key,
    make_validator,
    signer,
    unsigned_token,
)

COM = CloudName.COMMERCIAL
GOV = CloudName.GOVERNMENT
DEV_KID = "dev-local-kid"


def _entra(cloud: CloudName = COM, version: str = "2.0", **overrides: Any) -> str:
    return signer().sign(entra_claims(cloud, version=version, **overrides))


def _without(claim: str) -> str:
    return signer().sign({k: v for k, v in entra_claims().items() if k != claim})


def _dev(**extra: Any) -> str:
    return signer(DEV_KID).mint(audience=AUDIENCE, object_id=OBJECT_ID, now=T0, extra=extra)


# (deployment, token) -> "accept" or the reason code. "local" trusts the dev issuer.
DECISIONS: list[tuple[str, str, Callable[[], str], str]] = [
    # accepted
    ("com_v2", "com", lambda: _entra(), "accept"),
    ("com_v1", "com", lambda: _entra(version="1.0"), "accept"),
    ("gov_v2", "gov", lambda: _entra(GOV), "accept"),
    ("gov_v1", "gov", lambda: _entra(GOV, "1.0"), "accept"),
    ("tid_upper_case", "com", lambda: _entra(tid=TENANT.upper()), "accept"),
    ("dev_when_local", "local", lambda: _dev(), "accept"),
    ("entra_when_local", "local", lambda: _entra(), "accept"),
    ("exp_inside_leeway", "com", lambda: _entra(exp=int(T0) - 59), "accept"),
    ("nbf_inside_leeway", "com", lambda: _entra(nbf=int(T0) + 60), "accept"),
    # issuer and cloud
    ("com_v2_on_gov", "gov", lambda: _entra(), "wrong_issuer"),
    ("com_v1_on_gov", "gov", lambda: _entra(version="1.0"), "wrong_issuer"),
    ("gov_v2_on_com", "com", lambda: _entra(GOV), "wrong_issuer"),
    ("gov_v1_on_com", "com", lambda: _entra(GOV, "1.0"), "wrong_issuer"),
    (
        "generic_oidc_issuer",
        "com",
        lambda: _entra(iss="https://idp.example/realms/ns"),
        "wrong_issuer",
    ),
    ("dev_on_prod", "com", lambda: _dev(), "unknown_kid"),
    ("dev_key_entra_issuer", "local", lambda: signer(DEV_KID).sign(entra_claims()), "wrong_issuer"),
    ("entra_key_dev_issuer", "local", lambda: _entra(iss=dev_issuer_for(TENANT)), "wrong_issuer"),
    # tenant, version, audience
    ("wrong_tenant", "com", lambda: _entra(tid=OTHER_TENANT), "wrong_tenant"),
    ("tenant_not_string", "com", lambda: _entra(tid=7), "wrong_tenant"),
    ("version_mismatch", "com", lambda: _entra(ver="1.0"), "token_version_mismatch"),
    ("wrong_audience", "com", lambda: _entra(aud="api://other"), "wrong_audience"),
    ("audience_list", "com", lambda: _entra(aud=[AUDIENCE]), "malformed_token"),
    # required claims (each Entra claim stays required)
    *[
        (f"missing_{name}", "com", lambda name=name: _without(name), "missing_claim")
        for name in ("iss", "aud", "exp", "nbf", "iat", "tid", "oid", "sub")
    ],
    ("oid_not_string", "com", lambda: _entra(oid=7), "malformed_token"),
    ("roles_not_list", "com", lambda: _entra(roles="Admin"), "malformed_token"),
    ("groups_not_list", "com", lambda: _entra(groups="g"), "malformed_token"),
    ("scp_not_string", "com", lambda: _entra(scp=["a"]), "malformed_token"),
    # lifetime
    ("expired", "com", lambda: _entra(exp=int(T0) - 60), "token_expired"),
    ("not_yet_valid", "com", lambda: _entra(nbf=int(T0) + 61), "token_not_yet_valid"),
    ("issued_in_future", "com", lambda: _entra(iat=int(T0) + 61), "token_not_yet_valid"),
    # keys and algorithms
    ("unknown_kid", "com", lambda: signer("rotated").sign(entra_claims()), "unknown_kid"),
    (
        "hs256_public_key",
        "com",
        lambda: hs256_with_public_key(entra_claims()),
        "disallowed_algorithm",
    ),
    (
        "alg_none",
        "com",
        lambda: unsigned_token({"alg": "none", "kid": ENTRA_KID}, entra_claims()),
        "disallowed_algorithm",
    ),
    (
        "forged",
        "com",
        lambda: signer("attacker").sign(entra_claims(), headers={"kid": ENTRA_KID}),
        "invalid_signature",
    ),
]


def _validator(deployment: str) -> Any:
    if deployment == "local":
        return make_validator(COM, env="local", dev=signer(DEV_KID))[0]
    return make_validator(GOV if deployment == "gov" else COM)[0]


@pytest.mark.parametrize(
    ("deployment", "build", "expected"),
    [d[1:] for d in DECISIONS],
    ids=[d[0] for d in DECISIONS],
)
async def test_entra_decision_is_unchanged(
    deployment: str, build: Callable[[], str], expected: str
) -> None:
    validator = _validator(deployment)
    if expected == "accept":
        assert (await validator.validate(build())).tenant_id == TENANT
        return
    with pytest.raises(UnauthorizedError) as info:
        await validator.validate(build())
    assert (info.value.status, info.value.reason) == (401, expected)


@pytest.mark.parametrize(
    ("deployment", "cloud", "version", "kind"),
    [
        ("com", COM, "2.0", "entra"),
        ("com", COM, "1.0", "entra"),
        ("gov", GOV, "2.0", "entra"),
        ("gov", GOV, "1.0", "entra"),
        ("local", COM, "2.0", "dev"),
    ],
)
async def test_entra_claims_are_unchanged(
    deployment: str, cloud: CloudName, version: str, kind: str
) -> None:
    dev = kind == "dev"
    issuer = (
        dev_issuer_for(TENANT)
        if dev
        else next(i for i, v in entra_issuers(cloud, TENANT).items() if v == version)
    )
    claims = await _validator(deployment).validate(_dev() if dev else _entra(cloud, version))
    assert claims.model_dump(mode="json") == {
        "issuer_kind": kind,
        "cloud": cloud.value,
        "issuer": issuer,
        "audience": AUDIENCE,
        "tenant_id": TENANT,
        "object_id": OBJECT_ID,
        "subject": f"dev-sub-{OBJECT_ID}" if dev else "pairwise-subject-1",
        "token_version": version,
        "issued_at": "2027-01-15T08:00:00Z",
        "not_before": "2027-01-15T08:00:00Z",
        "expires_at": "2027-01-15T09:00:00Z",
        "client_app_id": None if dev else "c0ffee00-0000-4000-8000-000000000001",
        "identity_type": None,
        "roles": [] if dev else ["Analyst"],
        "scopes": [] if dev else ["catalog.read", "reports.read"],
        "groups": [],
        "groups_overage": False,
    }


def test_entra_configuration_is_unchanged() -> None:
    assert set(JwtConfig.model_fields) == {
        "env",
        "cloud",
        "tenant_id",
        "audiences",
        "leeway_seconds",
        "dev_issuer",
    }
    assert entra_issuers(COM, TENANT) == {
        f"https://login.microsoftonline.com/{TENANT}/v2.0": "2.0",
        f"https://sts.windows.net/{TENANT}/": "1.0",
    }
    assert entra_issuers(GOV, TENANT) == {
        f"https://login.microsoftonline.us/{TENANT}/v2.0": "2.0",
        f"https://sts.usgovcloudapi.net/{TENANT}/": "1.0",
    }
