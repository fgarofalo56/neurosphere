"""Bounded read side of the blob quarantine store (PRP-79 item 3).

Why not ``BlobQuarantineReader.list_doc_ids``: it loads every blob name. This reader iterates
``BlobContainer.list_blobs`` itself and never EXAMINES more than ``max_blobs`` blobs per call.

* Blob listings are name-ordered, so the cursor is the doc id of the last blob examined; the next
  call resumes strictly after it. A blob inserted behind the cursor never shifts a page.
* Blobs at or before the cursor are skipped by NAME only (no download, not counted against the
  cap): the SDK has no start-after, so a deep cursor still walks the listing. The cap bounds the
  work done per blob (metadata checks and record downloads), which is what costs.
* Blob metadata (``reason``, ``customer_id``, ``quarantined_date``) only pre-filters. A loaded
  record is the authority: its ``customer_id`` is re-checked before it is returned.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import UTC
from typing import Final

from neurosphere_workers.ingestion.models import QuarantineRecord
from neurosphere_workers.ingestion.reasons import QuarantineReason
from neurosphere_workers.quarantine.blob import (
    RECORDS_PREFIX,
    BlobContainer,
    BlobQuarantineReader,
    record_blob_name,
)
from pydantic import ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

__all__ = [
    "DEFAULT_LIST_MAX_BLOBS",
    "DOC_ID_PATTERN",
    "QuarantineListSettings",
    "QuarantinePage",
    "QuarantineReader",
    "is_doc_id",
]

#: ``compute_doc_id`` is a sha256 hex digest and the blob layout is ``records/{doc_id}.json``.
DOC_ID_PATTERN: Final = r"^[0-9a-f]{64}$"
_DOC_ID: Final = re.compile(DOC_ID_PATTERN)
DEFAULT_LIST_MAX_BLOBS: Final = 5000
_SUFFIX: Final = ".json"
_log = logging.getLogger("neurosphere_api.quarantine")


def is_doc_id(value: str) -> bool:
    return _DOC_ID.fullmatch(value) is not None


class QuarantineListSettings(BaseSettings):
    """``NS_QUARANTINE_LIST_MAX_BLOBS``: blobs examined per list request."""

    model_config = SettingsConfigDict(env_prefix="NS_QUARANTINE_LIST_", frozen=True, extra="ignore")

    max_blobs: int = DEFAULT_LIST_MAX_BLOBS


@dataclass(frozen=True, slots=True)
class QuarantinePage:
    records: list[tuple[QuarantineRecord, bool]]  # (record, replayed)
    next_cursor: str | None
    truncated: bool


def _doc_id_of(name: str) -> str | None:
    if not (name.startswith(RECORDS_PREFIX) and name.endswith(_SUFFIX)):
        return None
    candidate = name[len(RECORDS_PREFIX) : -len(_SUFFIX)]
    return candidate if is_doc_id(candidate) else None


class QuarantineReader:
    def __init__(
        self, container: BlobContainer, *, max_blobs: int = DEFAULT_LIST_MAX_BLOBS
    ) -> None:
        if max_blobs < 1:
            raise ValueError("max_blobs must be at least 1")
        self._container = container
        self._max_blobs = max_blobs
        self._blobs = BlobQuarantineReader(container)

    async def _load(self, doc_id: str) -> QuarantineRecord | None:
        try:
            return await self._blobs.get(doc_id)
        except ValidationError:
            _log.warning("quarantine record unreadable: quarantine_record_invalid")
            return None

    async def get(self, doc_id: str, *, customer_id: str) -> tuple[QuarantineRecord, bool] | None:
        """The record and its replayed flag, or ``None`` (missing, unreadable or not visible)."""
        if not is_doc_id(doc_id):
            return None
        record = await self._load(doc_id)
        if record is None or not _visible(record, customer_id):
            return None
        return record, await self._blobs.is_replayed(doc_id)

    async def page(
        self,
        *,
        customer_id: str,
        reason: QuarantineReason | None,
        date: str | None,
        limit: int,
        cursor: str | None,
    ) -> QuarantinePage:
        after = record_blob_name(cursor) if cursor else None
        records: list[tuple[QuarantineRecord, bool]] = []
        examined = 0
        last_examined: str | None = None
        last_returned: str | None = None
        async for item in self._container.list_blobs(RECORDS_PREFIX, include=["metadata"]):
            name = item.name
            doc_id = _doc_id_of(name)
            if doc_id is None or (after is not None and name <= after):
                continue
            if len(records) >= limit:
                return QuarantinePage(records, last_returned, False)
            if examined >= self._max_blobs:
                return QuarantinePage(records, last_examined, True)
            examined += 1
            last_examined = doc_id
            meta = item.metadata or {}
            if reason is not None and meta.get("reason") != reason.value:
                continue
            if date is not None and meta.get("quarantined_date") != date:
                continue
            owner = meta.get("customer_id")
            if owner is not None and owner != customer_id:
                continue
            record = await self._load(doc_id)
            if record is None or not _visible(record, customer_id):
                continue
            if reason is not None and record.reason is not reason:
                continue
            if (
                date is not None
                and record.quarantined_at.astimezone(UTC).date().isoformat() != date
            ):
                continue
            records.append((record, await self._blobs.is_replayed(doc_id)))
            last_returned = doc_id
        return QuarantinePage(records, None, False)


def _visible(record: QuarantineRecord, customer_id: str) -> bool:
    return record.customer_id is None or record.customer_id == customer_id
