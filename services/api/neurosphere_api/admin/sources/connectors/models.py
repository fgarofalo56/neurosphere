"""Response models of the connector admin API (PRP-42).

Defined here, not the generated contract classes: a contract model used as ``response_model``
renames ``openapi.json`` components. A Key Vault secret URI is returned to the authorized admin
(it names which secret is used; it is not the secret); no value of any secret exists in the
store to return.
"""

from __future__ import annotations

from typing import Final, cast

from neurosphere_contracts.admin.v1.admin_config_document import AdminConfigDocument
from neurosphere_contracts.admin.v1.connector_config import ConnectorConfig
from pydantic import BaseModel, ConfigDict, Field

__all__ = ["ConnectorPage", "ConnectorView", "CredentialView", "view"]

MAX_PAGE_LIMIT: Final = 200


class CredentialView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: str
    secret_uri: str | None = None
    managed_identity_client_id: str | None = None
    # Names of a secret on AWS, Google Cloud or Kubernetes (PRP-94); never a value.
    secret_arn: str | None = None
    secret_version_name: str | None = None
    kubernetes_secret_name: str | None = None
    kubernetes_secret_key: str | None = None
    vault_mount: str | None = None
    vault_path: str | None = None
    vault_key: str | None = None


class ConnectorView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    connector_id: str
    connector_kind: str
    domain_ids: list[str]
    settings: dict[str, str | int | bool]
    credential: CredentialView | None
    enabled: bool
    status: str
    version: int
    updated_at: str
    updated_by: str
    #: Non-blocking findings of the write, e.g. ``producer_not_in_store``.
    warnings: list[str] = Field(default_factory=list)


class ConnectorPage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[ConnectorView]
    #: The credential reference kinds this deployment can resolve (from ``NS_PLATFORM``).
    credential_kinds: list[str] = Field(default_factory=list)


def view(document: AdminConfigDocument, warnings: tuple[str, ...] = ()) -> ConnectorView:
    body = document.body
    assert isinstance(body, ConnectorConfig)
    credential = body.credential
    return ConnectorView(
        connector_id=body.connector_id.root,
        connector_kind=body.connector_kind,
        domain_ids=[d.root for d in body.domain_ids],
        settings={
            k: cast("str | int | bool", getattr(v, "root", v)) for k, v in body.settings.items()
        },
        credential=None
        if credential is None
        else CredentialView(
            kind=credential.kind,
            secret_uri=credential.secret_uri,
            managed_identity_client_id=credential.managed_identity_client_id,
            secret_arn=credential.secret_arn,
            secret_version_name=credential.secret_version_name,
            kubernetes_secret_name=credential.kubernetes_secret_name,
            kubernetes_secret_key=credential.kubernetes_secret_key,
            vault_mount=credential.vault_mount,
            vault_path=credential.vault_path,
            vault_key=credential.vault_key,
        ),
        enabled=body.enabled,
        status=document.status,
        version=document.version.root,
        updated_at=document.updated_at.root,
        updated_by=document.updated_by.root,
        warnings=list(warnings),
    )
