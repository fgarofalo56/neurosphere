"""Redacted, pseudonymized blob archive (PRP-07 item 4).

One sink = ONE cloud and ONE storage account. An event tagged for another cloud is refused
before anything is serialized or written, so Government data can never land in a
Commercial-configured account (and vice versa).

Idempotence: the blob name is deterministic (partition + ``doc_id``) and the upload uses
``overwrite=False``; "already exists" counts as success (first write wins; the content is
deterministic anyway). Retryable storage failures surface as ``DependencyTransientError``.

``build_manifest`` is separate from ``write`` on purpose: appending to a shared manifest per
event would race between concurrent writers. Run it AFTER a partition-day has settled, e.g. once
the day has closed plus the lateness window (late events are accepted and land in their event
day), and again whenever late events are backfilled. It lists the blobs, rewrites
``manifest.json`` whole, and is safe to re-run at any time.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import date, datetime
from typing import Any

from neurosphere_core.errors import DependencyTransientError, ForbiddenError
from neurosphere_core.objectstore import ObjectStoreSource, as_object_store, underlying_error
from pydantic import BaseModel, ConfigDict, SecretStr

from neurosphere_workers.archive.serialize import (
    BLOB_SUFFIX,
    MANIFEST_NAME,
    build_blob,
    event_domain_id,
    partition_prefix,
    utc_now,
)
from neurosphere_workers.ingestion.models import NormalizedEvent, format_timestamp


class ManifestEntry(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    doc_id: str
    sha256: str | None  # the blob's recorded content hash (None if the blob lacks the metadata)


class Manifest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    customer_id: str
    domain_id: str | None
    day: date
    count: int
    generated_at: str
    entries: tuple[ManifestEntry, ...]


def _archive_transient() -> DependencyTransientError:
    """The adapter's transient failure under this module's own reason (reason codes unchanged)."""
    return DependencyTransientError("archive storage unavailable", reason="archive_storage")


class BlobArchiveSink:
    """Implements ``ArchiveSink`` over an ``ObjectStore`` (a raw SDK container is wrapped)."""

    def __init__(
        self,
        container: ObjectStoreSource,
        *,
        cloud: str,
        pseudonym_key: SecretStr,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        if cloud not in {"commercial", "government"}:
            raise ValueError("cloud must be 'commercial' or 'government'")
        self._store = as_object_store(container)
        self._cloud = cloud
        self._key = pseudonym_key.get_secret_value().encode("utf-8")
        self._clock = clock

    @property
    def cloud(self) -> str:
        return self._cloud

    async def write(self, event: NormalizedEvent) -> None:
        if event.message.cloud != self._cloud or event.contract.cloud != self._cloud:
            raise ForbiddenError(
                "event cloud does not match the archive's configured cloud", reason="cloud_mismatch"
            )
        blob = build_blob(event, self._key)
        try:
            # False means it already existed: a redelivery, first write wins.
            if not await self._store.put_if_absent(
                blob.name, blob.data, metadata={"sha256": blob.sha256}
            ):
                return
        except DependencyTransientError as exc:
            raise _archive_transient() from exc
        except ForbiddenError as exc:
            raise underlying_error(exc) from None  # an auth failure still crashes as it did

    async def build_manifest(self, customer_id: str, domain_id: str | None, day: date) -> Manifest:
        """(Re)write ``{partition-day}/manifest.json`` from the blobs currently present."""
        prefix = partition_prefix(customer_id, domain_id, day)
        entries: list[ManifestEntry] = []
        try:
            async for item in self._store.list(prefix):
                leaf = item.name[len(prefix) :]
                if "/" in leaf or not leaf.endswith(BLOB_SUFFIX):
                    continue  # the manifest itself, or anything not an archive record
                sha = item.metadata.get("sha256")
                entries.append(ManifestEntry(doc_id=leaf[: -len(BLOB_SUFFIX)], sha256=sha))
            entries.sort(key=lambda e: e.doc_id)
            manifest = Manifest(
                customer_id=customer_id,
                domain_id=domain_id,
                day=day,
                count=len(entries),
                generated_at=format_timestamp(self._clock()),
                entries=tuple(entries),
            )
            body: dict[str, Any] = manifest.model_dump(mode="json")
            data = json.dumps(body, sort_keys=True, separators=(",", ":")).encode("utf-8")
            await self._store.put(f"{prefix}{MANIFEST_NAME}", data)
        except DependencyTransientError as exc:
            raise _archive_transient() from exc
        except ForbiddenError as exc:
            raise underlying_error(exc) from None
        return manifest


def manifest_partition(event: NormalizedEvent) -> tuple[str, str | None]:
    """(customer_id, domain_id) of an event, for callers scheduling manifest builds."""
    return event.message.customer_id, event_domain_id(event)
