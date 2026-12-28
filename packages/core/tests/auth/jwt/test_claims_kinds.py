"""``VerifiedClaims`` per issuer kind (PRP-93 item 1): a tenant GUID for Entra, a label for OIDC."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from neurosphere_core.auth.jwt import VerifiedClaims
from neurosphere_core.cloud import CloudName
from pydantic import ValidationError

from .jwt_helpers import TENANT

NOW = datetime(2026, 12, 28, tzinfo=UTC)


def _claims(kind: str, tenant: str, version: str | None) -> VerifiedClaims:
    values: dict[str, Any] = {
        "issuer_kind": kind,
        "cloud": CloudName.COMMERCIAL,
        "issuer": "https://issuer.example",
        "audience": "api",
        "tenant_id": tenant,
        "object_id": "subject-1",
        "subject": "subject-1",
        "token_version": version,
        "issued_at": NOW,
        "not_before": NOW,
        "expires_at": NOW + timedelta(hours=1),
    }
    return VerifiedClaims(**values)


@pytest.mark.parametrize("label", ["acme", "acme-eu.prod_1", TENANT])
def test_oidc_accepts_a_label_even_a_guid_shaped_one(label: str) -> None:
    assert _claims("oidc", label, None).tenant_id == label


@pytest.mark.parametrize("label", ["", "Acme", "a:b", "a b", "a" * 129, "acme\n"])
def test_oidc_refuses_what_is_not_a_label(label: str) -> None:
    with pytest.raises(ValidationError):
        _claims("oidc", label, None)


@pytest.mark.parametrize("kind", ["entra", "dev"])
def test_entra_and_dev_need_a_guid(kind: str) -> None:
    assert _claims(kind, TENANT, "2.0").tenant_id == TENANT
    for tenant in ("acme", "a" * 36, TENANT.replace("-", ""), f"{{{TENANT}}}"):
        with pytest.raises(ValidationError):
            _claims(kind, tenant, "2.0")


def test_token_version_belongs_to_entra_only() -> None:
    with pytest.raises(ValidationError):
        _claims("entra", TENANT, None)
    with pytest.raises(ValidationError):
        _claims("oidc", "acme", "2.0")


def test_unknown_issuer_kind_is_refused() -> None:
    with pytest.raises(ValidationError):
        _claims("saml", "acme", None)
