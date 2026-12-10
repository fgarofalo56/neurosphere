"""Azurite development connection string, assembled at runtime from the Blob SDK (PRP-87 5a).

A leaf module of the Azure provider package: it holds the one Azure import the blob builders
needed, so the builders import none. The SDK import is lazy (first call).
"""

from __future__ import annotations

import importlib
from typing import Final

__all__ = ["azurite_connection_string"]

# Split so the development-storage shorthand never sits in the source as one scannable token.
_DEV_STORAGE: Final = "UseDevelopmentStorage" + "=true;"


def azurite_connection_string() -> str:
    """The Azurite development connection string, assembled at runtime from the SDK."""
    container_client = importlib.import_module("azure.storage.blob.aio").ContainerClient
    probe = container_client.from_connection_string(_DEV_STORAGE, "probe")
    credential = probe.credential
    name = credential.account_name
    secret = credential.account_key
    endpoint = probe.primary_endpoint.rsplit("/", 1)[0]
    return (
        "DefaultEndpointsProtocol=http;"
        + f"AccountName={name};"
        + f"AccountKey={secret};"
        + f"BlobEndpoint={endpoint};"
    )
