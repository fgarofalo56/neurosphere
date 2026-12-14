"""Azure credential adapter of the connector runner (PRP-117, clarification 19).

The one place of the runner that imports an Azure SDK. It carries the file name ``keyvault.py`` so
the adapter-boundary scan (``tests/architecture/boundary.py``, ``*/keyvault.py``) recognises it as
an adapter path, as it does ``connector_config/keyvault.py`` whose credential handling it mirrors:
``DefaultAzureCredential`` (workload identity) with the cloud's login authority and an optional
``managed_identity_client_id``. ``tokens.py`` stays vendor-free and receives this as its default
credential factory. The import is lazy so a worker that never runs the role never loads the SDK.
"""

from __future__ import annotations

from typing import Any, Protocol

__all__ = ["CredentialFactory", "default_credential_factory"]


class Credential(Protocol):
    def get_token(self, *scopes: str) -> Any: ...

    def close(self) -> None: ...


class CredentialFactory(Protocol):
    """``(authority, managed_identity_client_id) -> credential``. Called in a worker thread."""

    def __call__(self, authority: str, client_id: str | None, /) -> Credential: ...


def default_credential_factory(authority: str, client_id: str | None, /) -> Credential:
    """``DefaultAzureCredential`` for the cloud authority, bound to ``client_id`` when given."""
    from azure.identity import DefaultAzureCredential

    options: dict[str, Any] = {"authority": authority}
    if client_id is not None:
        options["managed_identity_client_id"] = client_id
    return DefaultAzureCredential(**options)  # type: ignore[no-any-return]
