"""Safety-record store port and its in-memory twin (PRP-131 item 1).

Container ``safety_evaluation_records`` (partition ``/customer_id`` + ``/domain_id``). Records are
immutable: ``put`` is create-only and idempotent by record id. The same id with the same request
digest returns the stored record (``created`` False); with another digest it is a conflict
(``StaleVersionError``, reason ``safety_record_conflict``), never a silent overwrite. Reads are
partition-bound: a caller names the customer and domain, so a record of another customer or domain
cannot be reached through an id.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Final, Protocol, runtime_checkable

from neurosphere_contracts.evaluation.v1.safety_evaluation_record import SafetyEvaluationRecord
from pydantic import ValidationError

from neurosphere_core.errors import DependencyTransientError, StaleVersionError
from neurosphere_core.evaluation.safety.models import StoredSafetyRecord

__all__ = [
    "CONFLICT",
    "DOC_TYPE",
    "MAX_LIST",
    "InMemorySafetyEvaluationStore",
    "PutResult",
    "SafetyEvaluationStore",
    "document_of",
    "performed_key",
    "stored_from_document",
]

DOC_TYPE: Final = "safety_record"
CONFLICT: Final = "safety_record_conflict"
MAX_LIST: Final = 200
_STORE_ONLY: Final = frozenset({"id", "doc_type", "request_digest", "performed_key"})


@dataclass(frozen=True, slots=True)
class PutResult:
    stored: StoredSafetyRecord
    created: bool


def performed_key(record: SafetyEvaluationRecord) -> str:
    """Fixed-width UTC key so string order is time order (also stored for ``ORDER BY``)."""
    text = record.performed_at.root
    moment = datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(UTC)
    return moment.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def document_of(record: SafetyEvaluationRecord, digest: str) -> dict[str, Any]:
    body = record.model_dump(mode="json")
    body["id"] = record.record_id.root
    body["doc_type"] = DOC_TYPE
    body["request_digest"] = digest
    body["performed_key"] = performed_key(record)
    return body


def stored_from_document(document: dict[str, Any]) -> StoredSafetyRecord:
    body = {k: v for k, v in document.items() if k not in _STORE_ONLY and not k.startswith("_")}
    try:
        record = SafetyEvaluationRecord.model_validate(body)
    except ValidationError as exc:
        raise DependencyTransientError(
            "a stored safety record failed validation",
            reason="upstream_invalid",
            upstream_invalid=True,
        ) from exc
    return StoredSafetyRecord(record, str(document.get("request_digest", "")))


def _conflict() -> StaleVersionError:
    return StaleVersionError("the idempotency key was used with another request", reason=CONFLICT)


@runtime_checkable
class SafetyEvaluationStore(Protocol):
    async def put(self, record: SafetyEvaluationRecord, *, request_digest: str) -> PutResult:
        """Create-only, idempotent by record id (see the module docstring)."""
        ...

    async def get(
        self, customer_id: str, domain_id: str, record_id: str
    ) -> StoredSafetyRecord | None: ...

    async def list_for_subject(
        self, customer_id: str, domain_id: str, subject_id: str, *, limit: int = 50
    ) -> list[StoredSafetyRecord]:
        """Newest ``performed_at`` first, at most ``limit`` (capped at :data:`MAX_LIST`)."""
        ...


class InMemorySafetyEvaluationStore:
    """Process-local twin (``NS_ENV=local`` and tests only)."""

    def __init__(self) -> None:
        self._docs: dict[tuple[str, str, str], dict[str, Any]] = {}

    async def put(self, record: SafetyEvaluationRecord, *, request_digest: str) -> PutResult:
        key = (record.customer_id.root, record.domain_id.root, record.record_id.root)
        existing = self._docs.get(key)
        if existing is None:
            self._docs[key] = document_of(record, request_digest)
            return PutResult(StoredSafetyRecord(record.model_copy(deep=True), request_digest), True)
        if existing.get("request_digest") != request_digest:
            raise _conflict()
        return PutResult(stored_from_document(copy.deepcopy(existing)), False)

    async def get(
        self, customer_id: str, domain_id: str, record_id: str
    ) -> StoredSafetyRecord | None:
        found = self._docs.get((customer_id, domain_id, record_id))
        return None if found is None else stored_from_document(copy.deepcopy(found))

    async def list_for_subject(
        self, customer_id: str, domain_id: str, subject_id: str, *, limit: int = 50
    ) -> list[StoredSafetyRecord]:
        rows = [
            doc
            for (customer, domain, _), doc in self._docs.items()
            if customer == customer_id and domain == domain_id and doc["subject_id"] == subject_id
        ]
        rows.sort(key=lambda d: (d["performed_key"], d["id"]), reverse=True)
        return [
            stored_from_document(copy.deepcopy(d)) for d in rows[: max(1, min(limit, MAX_LIST))]
        ]
