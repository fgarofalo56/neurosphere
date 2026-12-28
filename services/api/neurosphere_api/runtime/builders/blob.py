"""Archive blob container for the replay reader (PRP-29 item 7).

The replay API reads the redacted archive the ingestion worker writes, so the container name and
storage account are the worker's own settings (``NS_ARCHIVE_CONTAINER``, default ``ns-archive``,
and ``NS_ARCHIVE_STORAGE_ACCOUNT``); the API never writes to it.

* ``NS_ENV=local``: ``NS_BLOB_CONNECTION_STRING`` when set, else the Azurite development
  assembly, built at runtime from the SDK's own development-storage parsing so no
  connection-string literal lives in this file (precedent: ``infra/dr/ns_dr_emulator.py``).
* Any other environment: the account URL of the deployment's cloud plus ``DefaultAzureCredential``
  with the environment credential excluded (managed or workload identity only), as the scan
  bootstrap does.

Test code supplies a prebuilt (fake) container through ``CompositionOverrides.blob_client``; that
object is owned by the test and is never closed here. Failures are reason codes, never values.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from neurosphere_core.clients.factories import ENV_BLOB_CONNECTION_STRING, blob_account_url
from neurosphere_core.cloud import Settings
from neurosphere_core.errors import InvalidSchemaError
from neurosphere_core.platform.registry import PortName
from neurosphere_core.platform.target import DeploymentTarget
from neurosphere_workers.archive.settings import ArchiveSettings
from pydantic import ValidationError

from neurosphere_api.runtime.backends.devstorage import azurite_connection_string
from neurosphere_api.runtime.backends.ports import ApiPortName
from neurosphere_api.runtime.builders import BuildContext, ComponentUnavailableError

__all__ = ["archive_container", "azurite_connection_string"]


def _archive_settings() -> ArchiveSettings:
    try:
        return ArchiveSettings()
    except ValidationError:
        raise ComponentUnavailableError("archive_settings_invalid") from None


def _local_client(ctx: BuildContext, environ: Mapping[str, str], container: str) -> Any:
    connection = environ.get(ENV_BLOB_CONNECTION_STRING) or azurite_connection_string()
    try:
        return ctx.port(
            ApiPortName.blob_container_client, container=container, connection_string=connection
        )
    except ValueError:
        raise ComponentUnavailableError("blob_connection_invalid") from None


def _identity_client(ctx: BuildContext, settings: Settings, archive: ArchiveSettings) -> Any:
    if not archive.storage_account:
        raise ComponentUnavailableError("archive_account_missing")
    try:
        url = blob_account_url(settings.cloud_profile, archive.storage_account)
    except (ValueError, InvalidSchemaError):
        raise ComponentUnavailableError("archive_account_invalid") from None
    credential = ctx.port(
        ApiPortName.credential,
        authority=settings.cloud_profile.login_host,
        exclude_environment_credential=True,
    )
    ctx.on_shutdown(credential.close)
    return ctx.port(
        ApiPortName.blob_container_client,
        account_url=url,
        container=archive.container,
        credential=credential,
    )


def archive_container(ctx: BuildContext) -> object:
    """The archive container: an aio ``ContainerClient``, the platform's ``ObjectStore`` off
    Azure, or the test override."""
    if ctx.overrides.blob_client is not None:
        return ctx.overrides.blob_client
    if ctx.settings.platform is not DeploymentTarget.AZURE:
        return ctx.port(PortName.object_store, purpose="replay")  # closed with the composition
    archive = _archive_settings()
    if ctx.settings.env == "local":
        client = _local_client(ctx, ctx.environ, archive.container)
    else:
        client = _identity_client(ctx, ctx.settings, archive)
    ctx.on_shutdown(client.close)
    return client
