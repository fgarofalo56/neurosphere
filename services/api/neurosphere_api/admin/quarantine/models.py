"""API-local view models of the quarantine read routes (PRP-79 item 3).

Members are exactly the fields of the worker's ``QuarantineRecord`` (plus ``replayed``). There is
no body member: the record itself never carries one (``find_body_fields`` is enforced there).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Final

from neurosphere_workers.ingestion.models import QuarantineRecord
from neurosphere_workers.ingestion.reasons import QuarantineReason
from pydantic import BaseModel, ConfigDict

__all__ = [
    "DEFAULT_PAGE_LIMIT",
    "MAX_PAGE_LIMIT",
    "QuarantineItemView",
    "QuarantinePageView",
    "QuarantineRecordView",
    "item_view",
    "record_view",
]

DEFAULT_PAGE_LIMIT: Final = 50
MAX_PAGE_LIMIT: Final = 200


class QuarantineItemView(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    doc_id: str
    reason: QuarantineReason
    attempts: int
    quarantined_at: datetime
    source_id: str | None
    event_id: str | None
    replayed: bool


class QuarantinePageView(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    items: list[QuarantineItemView]
    #: Pass as ``cursor`` for the next page; ``None`` when the listing is exhausted.
    next_cursor: str | None
    #: True when the scan stopped at ``NS_QUARANTINE_LIST_MAX_BLOBS`` (more blobs remain).
    truncated: bool


class QuarantineRecordView(QuarantineItemView):
    partition_id: str
    offset: str
    sequence_number: int
    enqueued_time: datetime
    customer_id: str | None
    #: Body-free payload when the bytes parsed as JSON; else ``None`` with the hash and size.
    payload: dict[str, Any] | list[Any] | None
    payload_sha256: str | None
    payload_bytes: int | None


def item_view(record: QuarantineRecord, replayed: bool) -> QuarantineItemView:
    return QuarantineItemView(
        doc_id=record.doc_id,
        reason=record.reason,
        attempts=record.attempts,
        quarantined_at=record.quarantined_at,
        source_id=record.source_id,
        event_id=record.event_id,
        replayed=replayed,
    )


def record_view(record: QuarantineRecord, replayed: bool) -> QuarantineRecordView:
    return QuarantineRecordView(
        **item_view(record, replayed).model_dump(),
        partition_id=record.partition_id,
        offset=record.offset,
        sequence_number=record.sequence_number,
        enqueued_time=record.enqueued_time,
        customer_id=record.customer_id,
        payload=record.payload,
        payload_sha256=record.payload_sha256,
        payload_bytes=record.payload_bytes,
    )
