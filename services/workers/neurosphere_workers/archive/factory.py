"""Optional wiring helper: build a ``BlobArchiveSink`` over a real ``ContainerClient``.

Follows ``neurosphere_core.clients.factories``: a connection string only when NS_ENV=local,
managed identity everywhere else. Not used by tests (they inject a fake container).
"""

from __future__ import annotations

from typing import Any

from neurosphere_core.clients.lifetime import ClientLifetime
from neurosphere_core.cloud import CloudName, Settings
from neurosphere_core.errors import InvalidSchemaError, ValidationIssue

from neurosphere_workers.archive.settings import ArchiveSettings, resolve_pseudonym_key
from neurosphere_workers.archive.sink import BlobArchiveSink
from neurosphere_workers.runtime.backends import provider_module

# Vendor-neutral alias: the async token credential is created by the caller, passed opaquely.
type AsyncTokenCredential = Any


def _config_error(pointer: str, detail: str) -> InvalidSchemaError:
    return InvalidSchemaError(detail, errors=[ValidationIssue(pointer, detail)], reason="config")


def require_sink_cloud(settings: Settings) -> str:
    """The cloud name sinks stamp on data; fail closed when it is unset (issue #30).

    Mirrors ``Settings.cloud_profile``: only NS_ENV=local may fall back to commercial. Anywhere
    else an unset cloud is a startup error, never a silent commercial default.
    """
    if settings.cloud is not None:
        return settings.cloud.value
    if settings.env == "local":
        return CloudName.COMMERCIAL.value
    raise _config_error("/cloud", "NS_CLOUD is required outside NS_ENV=local")


def create_archive_sink(
    settings: Settings,
    archive: ArchiveSettings,
    *,
    lifetime: ClientLifetime,
    credential: AsyncTokenCredential | None = None,
) -> BlobArchiveSink:
    """One sink for this deployment's cloud and its single archive storage account."""
    cloud = require_sink_cloud(settings)
    # The Azure provider builds the container client (loaded by name; no Azure import here).
    client = provider_module().new_archive_container(
        settings, archive, lifetime=lifetime, credential=credential
    )
    lifetime.register(client)
    return BlobArchiveSink(
        client, cloud=cloud, pseudonym_key=resolve_pseudonym_key(archive, env=settings.env)
    )
