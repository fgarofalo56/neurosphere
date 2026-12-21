"""Cosmos NoSQL :class:`~neurosphere_core.evaluation.safety.store.SafetyEvaluationStore`.

Container ``safety_evaluation_records`` (declared in ``neurosphere_core.stores.containers``; this
module never creates it), hierarchical partition key ``/customer_id`` + ``/domain_id``. Create is
create-only; a 409 reads the stored document and answers the idempotent replay or the conflict.
Queries are parameterized and run inside one partition with a single ``ORDER BY`` field. Outages
become ``dependency_transient`` ``safety_store_unavailable``; 429 becomes ``rate_limited``.
Messages never echo SDK text or documents.
"""

from __future__ import annotations

from typing import Any, Final, NoReturn

from azure.cosmos.aio import ContainerProxy
from azure.cosmos.exceptions import (
    CosmosHttpResponseError,
    CosmosResourceExistsError,
    CosmosResourceNotFoundError,
)
from neurosphere_contracts.evaluation.v1.safety_evaluation_record import SafetyEvaluationRecord

from neurosphere_core.errors import (
    DependencyTransientError,
    NeuroSphereError,
    RateLimitedError,
    StaleVersionError,
)
from neurosphere_core.evaluation.safety.models import StoredSafetyRecord
from neurosphere_core.evaluation.safety.store import (
    CONFLICT,
    DOC_TYPE,
    MAX_LIST,
    PutResult,
    document_of,
    stored_from_document,
)

__all__ = [
    "DEFAULT_SAFETY_CONTAINER",
    "PARTITION_KEY_PATHS",
    "CosmosSafetyEvaluationStore",
    "safety_store_on_database",
]

DEFAULT_SAFETY_CONTAINER: Final = "safety_evaluation_records"
PARTITION_KEY_PATHS: Final = ("/customer_id", "/domain_id")


def _raise_mapped(exc: Exception) -> NoReturn:
    if isinstance(exc, NeuroSphereError):
        raise exc
    if isinstance(exc, CosmosHttpResponseError) and exc.status_code == 429:
        raise RateLimitedError(1, "safety record store throttled the request") from exc
    raise DependencyTransientError(
        "safety record store is unavailable", reason="safety_store_unavailable"
    ) from exc


def _plain(raw: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in raw.items() if not k.startswith("_")}


class CosmosSafetyEvaluationStore:
    def __init__(self, container: ContainerProxy) -> None:
        self._container = container

    async def _read(
        self, customer_id: str, domain_id: str, record_id: str
    ) -> dict[str, Any] | None:
        try:
            raw = await self._container.read_item(
                item=record_id, partition_key=[customer_id, domain_id]
            )
        except CosmosResourceNotFoundError:
            return None
        except Exception as exc:
            _raise_mapped(exc)
        return _plain(raw)

    async def put(self, record: SafetyEvaluationRecord, *, request_digest: str) -> PutResult:
        document = document_of(record, request_digest)
        try:
            await self._container.create_item(body=document)
        except CosmosResourceExistsError:
            existing = await self._read(
                record.customer_id.root, record.domain_id.root, record.record_id.root
            )
            if existing is None:  # deleted between the 409 and the read: report the outage
                raise DependencyTransientError(
                    "safety record store is unavailable", reason="safety_store_unavailable"
                ) from None
            if existing.get("request_digest") != request_digest:
                raise StaleVersionError(
                    "the idempotency key was used with another request", reason=CONFLICT
                ) from None
            return PutResult(stored_from_document(existing), False)
        except Exception as exc:
            _raise_mapped(exc)
        return PutResult(StoredSafetyRecord(record.model_copy(deep=True), request_digest), True)

    async def get(
        self, customer_id: str, domain_id: str, record_id: str
    ) -> StoredSafetyRecord | None:
        row = await self._read(customer_id, domain_id, record_id)
        if row is None or row.get("doc_type") != DOC_TYPE:
            return None
        return stored_from_document(row)

    async def list_for_subject(
        self, customer_id: str, domain_id: str, subject_id: str, *, limit: int = 50
    ) -> list[StoredSafetyRecord]:
        sql = (
            "SELECT TOP @limit * FROM c WHERE c.doc_type = @doc_type AND c.subject_id = @subject "
            "ORDER BY c.performed_key DESC"
        )
        params: list[dict[str, Any]] = [
            {"name": "@limit", "value": max(1, min(limit, MAX_LIST))},
            {"name": "@doc_type", "value": DOC_TYPE},
            {"name": "@subject", "value": subject_id},
        ]
        try:
            rows = [
                _plain(raw)
                async for raw in self._container.query_items(
                    sql, parameters=params, partition_key=[customer_id, domain_id]
                )
            ]
        except Exception as exc:
            _raise_mapped(exc)
        return [stored_from_document(r) for r in rows]


def safety_store_on_database(database: Any) -> CosmosSafetyEvaluationStore:
    """The store on an aio ``DatabaseProxy`` (the API builder hands its shared one)."""
    return CosmosSafetyEvaluationStore(database.get_container_client(DEFAULT_SAFETY_CONTAINER))
