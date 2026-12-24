"""Blob-storage access for Cost Management exports via ``azure-storage-blob`` (async).

Uses only ``ContainerClient(account_url, container_name, credential=...)``,
``get_blob_client(blob).download_blob().readall()`` and ``list_blobs(name_starts_with=...)``
from the documented client library
(https://learn.microsoft.com/python/api/azure-storage-blob/). The export writes
``manifest.json`` next to its partitions. The operator names it one of two ways:

- ``manifest_blob``: the full blob path of one run's manifest, read as is.
- ``export_folder``: ``<directory>/<exportName>``. The documented layout is
  ``<folder>/<YYYYMMDD-YYYYMMDD>/<RunID>/manifest.json`` with one or several run ids per month
  (https://learn.microsoft.com/azure/cost-management-billing/costs/tutorial-improved-exports#faq).
  The newest closed month's most recently written manifest is chosen on every read; one
  written before the month settled is never used.

The credential is injected (async token credential); none is created here, and no
network is touched until a read is called.
"""

from __future__ import annotations

import importlib
import re
from collections.abc import Iterable
from datetime import UTC, date, datetime, timedelta
from typing import Any, Final

from neurosphere_connector.health import Clock, utc_now
from neurosphere_core.errors import (
    DependencyTransientError,
    ForbiddenError,
    InvalidSchemaError,
    NeuroSphereError,
    RateLimitedError,
    UnauthorizedError,
)

from neurosphere_connector_azure_billing.export_reader import (
    ExportBlobNotFoundError,
    ExportNoClosedMonthError,
)

__all__ = [
    "MAX_LISTED_BLOBS",
    "MONTH_SETTLE_DAYS",
    "AzureBlobExportSource",
    "select_manifest",
]

#: Full UTC days that must pass after a calendar month ends before an export of it counts:
#: a file written earlier is ignored. The poller keeps the first amount posted for a day, so
#: a file from before late usage has settled would lock in wrong numbers.
MONTH_SETTLE_DAYS: Final = 5
#: Most blobs one folder listing may return. The listing is in name order, so cutting it short
#: would hide the newest months: going over is an error, never a truncation.
MAX_LISTED_BLOBS: Final = 50_000
_RUN_MANIFEST = re.compile(r"([0-9]{8})-([0-9]{8})/[^/]+/manifest\.json")


def _period_month(start_text: str, end_text: str) -> tuple[int, int] | None:
    """The (year, month) of a ``YYYYMMDD-YYYYMMDD`` period covering one whole month.

    A run over selected days is not the month: reading it would leave the rest unreported.
    """
    try:
        start = datetime.strptime(start_text, "%Y%m%d").date()
        end = datetime.strptime(end_text, "%Y%m%d").date()
    except ValueError:
        return None
    next_day = end + timedelta(days=1)
    if start.day != 1 or next_day.day != 1 or (start.year, start.month) != (end.year, end.month):
        return None
    return start.year, start.month


def _settled_at(month: tuple[int, int]) -> datetime:
    year, number = month
    following = date(year + 1, 1, 1) if number == 12 else date(year, number + 1, 1)
    month_end = datetime(following.year, following.month, 1, tzinfo=UTC)
    return month_end + timedelta(days=MONTH_SETTLE_DAYS)


def select_manifest(
    blobs: Iterable[tuple[str, datetime]], *, folder: str, now: datetime
) -> str | None:
    """The manifest to read from ``(name, last_modified)`` pairs, or None without a closed month.

    Only ``<folder>/<period>/<run id>/manifest.json`` counts, and only when it was written
    after its month settled. The newest such month wins and, within it, the latest
    ``last_modified``.
    """
    prefix = f"{folder}/"
    best: tuple[tuple[int, int], datetime, str] | None = None
    for name, modified in blobs:
        if not name.startswith(prefix):
            continue
        match = _RUN_MANIFEST.fullmatch(name[len(prefix) :])
        if match is None:
            continue
        month = _period_month(match[1], match[2])
        if month is None:
            continue
        settled = _settled_at(month)
        if now < settled or modified < settled:
            continue
        candidate = (month, modified, name)
        if best is None or candidate > best:
            best = candidate
    return None if best is None else best[2]


def _map(exc: Exception) -> NeuroSphereError:
    if isinstance(exc, NeuroSphereError):
        return exc
    status = getattr(exc, "status_code", None)
    if status == 429:
        return RateLimitedError(retry_after_seconds=30)
    if status == 401:
        return UnauthorizedError()
    if status == 403:
        return ForbiddenError()
    return DependencyTransientError()


class AzureBlobExportSource:
    """``ExportBlobSource`` over one storage container."""

    def __init__(
        self,
        *,
        account_url: str,
        container: str,
        manifest_blob: str | None = None,
        export_folder: str | None = None,
        credential: Any,
        clock: Clock = utc_now,
    ) -> None:
        if (manifest_blob is None) == (export_folder is None):
            raise ValueError("exactly one of manifest_blob and export_folder is required")
        module = importlib.import_module("azure.storage.blob.aio")
        self._container: Any = module.ContainerClient(account_url, container, credential=credential)
        self._export_folder = export_folder
        self._clock = clock
        #: The manifest of the current read (resolved by ``read_manifest`` in folder mode).
        self._manifest_blob = manifest_blob

    async def _download(self, name: str) -> bytes:
        try:
            stream = await self._container.get_blob_client(name).download_blob()
            data = await stream.readall()
        except Exception as exc:
            if getattr(exc, "status_code", None) == 404 and name != self._manifest_blob:
                raise ExportBlobNotFoundError(name) from None
            raise _map(exc) from None
        return bytes(data)

    async def _resolve_manifest(self, folder: str) -> str:
        listed: list[tuple[str, datetime]] = []
        count = 0
        try:
            async for blob in self._container.list_blobs(name_starts_with=f"{folder}/"):
                count += 1
                if count > MAX_LISTED_BLOBS:
                    raise InvalidSchemaError(
                        "export folder holds too many blobs",
                        reason="export_folder_listing_too_large",
                    )
                if blob.name.endswith("/manifest.json"):
                    listed.append((blob.name, blob.last_modified))
        except Exception as exc:
            raise _map(exc) from None
        chosen = select_manifest(listed, folder=folder, now=self._clock().astimezone(UTC))
        if chosen is None:
            raise ExportNoClosedMonthError
        return chosen

    async def read_manifest(self) -> bytes:
        if self._export_folder is not None:
            self._manifest_blob = await self._resolve_manifest(self._export_folder)
        assert self._manifest_blob is not None
        return await self._download(self._manifest_blob)

    async def read_blob(self, name: str) -> bytes:
        return await self._download(name)

    async def close(self) -> None:
        await self._container.close()
