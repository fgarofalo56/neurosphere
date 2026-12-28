"""``VerifiedClaims``: the only token-derived object scope derivation (item 2) may read.

It is built exclusively by ``JwtValidator`` (or, on a deployment with a generic OIDC issuer, by
``OidcValidator``) after signature, issuer, audience, tenant and lifetime checks pass. It
deliberately carries no name, UPN or email claims (pseudonymization is item 2's job, and those
claims are not needed for authorization), and no raw token material.
"""

from __future__ import annotations

import re
import uuid
from datetime import datetime
from typing import Final, Literal, Self

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from neurosphere_core.auth.jwt.config import TokenVersion
from neurosphere_core.cloud import CloudName

MAX_LIST_CLAIM_ITEMS = 256
_TENANT_LABEL: Final = re.compile(r"[a-z0-9._-]{1,128}")


class VerifiedClaims(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    issuer_kind: Literal["entra", "dev", "oidc"]
    cloud: CloudName
    issuer: str = Field(min_length=1, max_length=512)
    audience: str = Field(min_length=1, max_length=512)
    #: The tenant GUID (``entra``, ``dev``) or the configured tenant label (``oidc``).
    tenant_id: str = Field(min_length=1, max_length=128)
    object_id: str = Field(min_length=1, max_length=128)
    subject: str = Field(min_length=1, max_length=256)
    #: The Entra token version; ``None`` for ``oidc``, which has no such claim.
    token_version: TokenVersion | None
    issued_at: AwareDatetime
    not_before: AwareDatetime
    expires_at: AwareDatetime
    client_app_id: str | None = Field(default=None, min_length=1, max_length=128)
    identity_type: Literal["user", "app"] | None = None
    roles: tuple[str, ...] = Field(default=(), max_length=MAX_LIST_CLAIM_ITEMS)
    scopes: tuple[str, ...] = Field(default=(), max_length=MAX_LIST_CLAIM_ITEMS)
    groups: tuple[str, ...] = Field(default=(), max_length=MAX_LIST_CLAIM_ITEMS)
    # True when Entra signalled group overage (``hasgroups: true`` or ``_claim_names.groups``).
    # ``groups`` is then always empty: an overage token's group list must not be relied on
    # (PRP-138 clarification 11; no Microsoft Graph lookup is made).
    groups_overage: bool = False

    @model_validator(mode="after")
    def _fits_issuer_kind(self) -> Self:
        if self.issuer_kind == "oidc":
            if _TENANT_LABEL.fullmatch(self.tenant_id) is None:
                raise ValueError("tenant_id must be a tenant label for this issuer kind")
            if self.token_version is not None:
                raise ValueError("token_version is not defined for this issuer kind")
            return self
        if not _is_guid(self.tenant_id):
            raise ValueError("tenant_id must be a tenant GUID for this issuer kind")
        if self.token_version is None:
            raise ValueError("token_version is required for this issuer kind")
        return self

    def is_expired_at(self, now: datetime) -> bool:
        return now >= self.expires_at


def _is_guid(value: str) -> bool:
    try:
        return str(uuid.UUID(value)) == value.lower()
    except ValueError:
        return False
