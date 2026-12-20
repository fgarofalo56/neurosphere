"""Risk-register stores (PRP-127 item 3): one document port, three typed stores.

:class:`RiskDocuments` is the container-level port (create-only insert, ETag-conditional replace,
point read, bounded query inside one ``/customer_id`` + ``/domain_id`` partition). It has an
in-memory twin here and a Cosmos implementation in :mod:`.cosmos_store`. The typed stores add the
record rules:

* :class:`AiSystemStore`: ``ai_systems``, id = ``ai_system_id``; replace needs the ETag.
* :class:`DeterminationStore`: ``risk_determinations``, APPEND-ONLY: it has no replace and no
  delete, so an old determination can never be edited (a new one supersedes it through the
  system's ``current_determination_id``).
* :class:`ImpactAssessmentStore`: ``impact_assessments``, one document per version, id =
  ``<assessment_id>:<version>``. A version whose stored status is ``approved`` or ``superseded``
  is SEALED: replace refuses to change its sections (``impact_assessment_sealed``); only the
  ``approved -> superseded`` status move is accepted.

Stored documents carry the contract record plus ``id``, ``doc_type`` and, for assessments, the
store-only ``review_reason`` / ``decided_by``; those are stripped before contract validation.
"""

from __future__ import annotations

import copy
import itertools
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final, Protocol, runtime_checkable

from neurosphere_contracts.risk.v1.ai_system import AiSystem
from neurosphere_contracts.risk.v1.impact_assessment import ImpactAssessment
from neurosphere_contracts.risk.v1.risk_tier import RiskTierDetermination
from pydantic import ValidationError

from neurosphere_core.errors import DependencyTransientError, StaleVersionError
from neurosphere_core.risk.models import (
    StoredAssessment,
    StoredDetermination,
    StoredSystem,
)

__all__ = [
    "ASSESSMENT_DOC_TYPE",
    "DETERMINATION_DOC_TYPE",
    "DOCUMENT_EXISTS",
    "DOCUMENT_MODIFIED",
    "MAX_QUERY_LIMIT",
    "SEALED",
    "SYSTEM_DOC_TYPE",
    "AiSystemStore",
    "DeterminationStore",
    "ImpactAssessmentStore",
    "InMemoryRiskDocuments",
    "Query",
    "RiskDocuments",
    "RiskStores",
    "in_memory_risk_stores",
]

SYSTEM_DOC_TYPE: Final = "ai_system"
DETERMINATION_DOC_TYPE: Final = "risk_determination"
ASSESSMENT_DOC_TYPE: Final = "impact_assessment"
DOCUMENT_EXISTS: Final = "risk_document_exists"
DOCUMENT_MODIFIED: Final = "risk_document_modified"
SEALED: Final = "impact_assessment_sealed"
MAX_QUERY_LIMIT: Final = 200
_STORE_ONLY: Final = frozenset({"id", "doc_type", "review_reason", "decided_by"})
_SEALED_STATUSES: Final = frozenset({"approved", "superseded"})

Row = tuple[dict[str, Any], str]
"""A stored document and its ETag."""


@dataclass(frozen=True, slots=True)
class Query:
    """A bounded query inside one partition. Field names are fixed by the stores, never input."""

    doc_type: str
    equals: Mapping[str, str | int] | None = None
    contains: tuple[str, str] | None = None
    """``(array field, value)``: rows whose array field holds ``value``."""
    order_by: str = "id"
    descending: bool = False
    limit: int = 50


@runtime_checkable
class RiskDocuments(Protocol):
    """One container. Errors: ``StaleVersionError`` with :data:`DOCUMENT_EXISTS` /
    :data:`DOCUMENT_MODIFIED`; outages are ``DependencyTransientError``."""

    async def read(self, customer_id: str, domain_id: str, doc_id: str) -> Row | None: ...

    async def create(self, document: Mapping[str, Any]) -> Row: ...

    async def replace(self, document: Mapping[str, Any], *, if_match: str) -> Row: ...

    async def query(self, customer_id: str, domain_id: str, query: Query) -> list[Row]: ...


def _sort_key(row: dict[str, Any], field: str) -> tuple[str, str]:
    value = row.get(field)
    text = f"{value:020d}" if isinstance(value, int) else str(value or "")
    return (text, str(row.get("id", "")))


class InMemoryRiskDocuments:
    """Process-local :class:`RiskDocuments` (``NS_ENV=local`` and tests only)."""

    def __init__(self) -> None:
        self._rows: dict[tuple[str, str, str], Row] = {}
        self._etags = itertools.count(1)

    def _etag(self) -> str:
        return f'"mem-{next(self._etags)}"'

    async def read(self, customer_id: str, domain_id: str, doc_id: str) -> Row | None:
        row = self._rows.get((customer_id, domain_id, doc_id))
        return None if row is None else (copy.deepcopy(row[0]), row[1])

    async def create(self, document: Mapping[str, Any]) -> Row:
        key = (str(document["customer_id"]), str(document["domain_id"]), str(document["id"]))
        if key in self._rows:
            raise StaleVersionError("the document exists", reason=DOCUMENT_EXISTS)
        row = (copy.deepcopy(dict(document)), self._etag())
        self._rows[key] = row
        return copy.deepcopy(row[0]), row[1]

    async def replace(self, document: Mapping[str, Any], *, if_match: str) -> Row:
        key = (str(document["customer_id"]), str(document["domain_id"]), str(document["id"]))
        current = self._rows.get(key)
        if current is None or current[1] != if_match:
            raise StaleVersionError("the document changed", reason=DOCUMENT_MODIFIED)
        row = (copy.deepcopy(dict(document)), self._etag())
        self._rows[key] = row
        return copy.deepcopy(row[0]), row[1]

    async def query(self, customer_id: str, domain_id: str, query: Query) -> list[Row]:
        found: list[Row] = []
        for (customer, domain, _), (doc, etag) in self._rows.items():
            if customer != customer_id or domain != domain_id:
                continue
            if doc.get("doc_type") != query.doc_type:
                continue
            if query.equals and any(doc.get(k) != v for k, v in query.equals.items()):
                continue
            if query.contains is not None:
                field, value = query.contains
                if value not in (doc.get(field) or ()):
                    continue
            found.append((copy.deepcopy(doc), etag))
        found.sort(key=lambda row: _sort_key(row[0], query.order_by), reverse=query.descending)
        return found[: max(1, min(query.limit, MAX_QUERY_LIMIT))]


def _contract_body(document: Mapping[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in document.items() if k not in _STORE_ONLY and not k.startswith("_")}


def _invalid_record() -> DependencyTransientError:
    return DependencyTransientError(
        "a stored risk record failed validation", reason="upstream_invalid", upstream_invalid=True
    )


class AiSystemStore:
    def __init__(self, documents: RiskDocuments) -> None:
        self._docs = documents

    @staticmethod
    def _document(system: AiSystem) -> dict[str, Any]:
        body = system.model_dump(mode="json")
        body["id"] = system.ai_system_id.root
        body["doc_type"] = SYSTEM_DOC_TYPE
        return body

    @staticmethod
    def _stored(row: Row) -> StoredSystem:
        try:
            return StoredSystem(AiSystem.model_validate(_contract_body(row[0])), row[1])
        except ValidationError as exc:
            raise _invalid_record() from exc

    async def get(self, customer_id: str, domain_id: str, ai_system_id: str) -> StoredSystem | None:
        row = await self._docs.read(customer_id, domain_id, ai_system_id)
        if row is None or row[0].get("doc_type") != SYSTEM_DOC_TYPE:
            return None
        return self._stored(row)

    async def create(self, system: AiSystem) -> StoredSystem:
        return self._stored(await self._docs.create(self._document(system)))

    async def replace(self, system: AiSystem, *, if_match: str) -> StoredSystem:
        return self._stored(await self._docs.replace(self._document(system), if_match=if_match))

    async def list(
        self,
        customer_id: str,
        domain_id: str,
        *,
        containing: str | None = None,
        limit: int = 50,
    ) -> list[StoredSystem]:
        query = Query(
            doc_type=SYSTEM_DOC_TYPE,
            contains=None if containing is None else ("member_ids", containing),
            order_by="ai_system_id",
            limit=limit,
        )
        return [self._stored(row) for row in await self._docs.query(customer_id, domain_id, query)]


class DeterminationStore:
    """Append-only: ``create`` and reads only (no replace, no delete)."""

    def __init__(self, documents: RiskDocuments) -> None:
        self._docs = documents

    @staticmethod
    def _stored(row: Row) -> StoredDetermination:
        try:
            record = RiskTierDetermination.model_validate(_contract_body(row[0]))
        except ValidationError as exc:
            raise _invalid_record() from exc
        return StoredDetermination(record, row[1])

    async def get(
        self, customer_id: str, domain_id: str, determination_id: str
    ) -> StoredDetermination | None:
        row = await self._docs.read(customer_id, domain_id, determination_id)
        if row is None or row[0].get("doc_type") != DETERMINATION_DOC_TYPE:
            return None
        return self._stored(row)

    async def create(self, determination: RiskTierDetermination) -> StoredDetermination:
        body = determination.model_dump(mode="json")
        body["id"] = determination.determination_id.root
        body["doc_type"] = DETERMINATION_DOC_TYPE
        return self._stored(await self._docs.create(body))

    async def list_for_system(
        self, customer_id: str, domain_id: str, ai_system_id: str, *, limit: int = 50
    ) -> list[StoredDetermination]:
        query = Query(
            doc_type=DETERMINATION_DOC_TYPE,
            equals={"ai_system_id": ai_system_id},
            order_by="determined_at",
            descending=True,
            limit=limit,
        )
        return [self._stored(row) for row in await self._docs.query(customer_id, domain_id, query)]


def assessment_document_id(assessment_id: str, version: int) -> str:
    return f"{assessment_id}:{version}"


class ImpactAssessmentStore:
    """One document per version; approved and superseded versions are sealed."""

    def __init__(self, documents: RiskDocuments) -> None:
        self._docs = documents

    @staticmethod
    def _document(
        assessment: ImpactAssessment, review_reason: str | None, decided_by: str | None
    ) -> dict[str, Any]:
        body = assessment.model_dump(mode="json")
        body["id"] = assessment_document_id(assessment.assessment_id.root, assessment.version)
        body["doc_type"] = ASSESSMENT_DOC_TYPE
        body["review_reason"] = review_reason
        body["decided_by"] = decided_by
        return body

    @staticmethod
    def _stored(row: Row) -> StoredAssessment:
        doc = row[0]
        try:
            record = ImpactAssessment.model_validate(_contract_body(doc))
        except ValidationError as exc:
            raise _invalid_record() from exc
        reason = doc.get("review_reason")
        decided_by = doc.get("decided_by")
        return StoredAssessment(
            record,
            row[1],
            review_reason=reason if isinstance(reason, str) else None,
            decided_by=decided_by if isinstance(decided_by, str) else None,
        )

    async def get(
        self, customer_id: str, domain_id: str, assessment_id: str, version: int
    ) -> StoredAssessment | None:
        row = await self._docs.read(
            customer_id, domain_id, assessment_document_id(assessment_id, version)
        )
        if row is None or row[0].get("doc_type") != ASSESSMENT_DOC_TYPE:
            return None
        return self._stored(row)

    async def create(self, assessment: ImpactAssessment) -> StoredAssessment:
        return self._stored(await self._docs.create(self._document(assessment, None, None)))

    async def replace(
        self,
        assessment: ImpactAssessment,
        *,
        if_match: str,
        review_reason: str | None = None,
        decided_by: str | None = None,
    ) -> StoredAssessment:
        current = await self.get(
            assessment.customer_id.root,
            assessment.domain_id.root,
            assessment.assessment_id.root,
            assessment.version,
        )
        if current is None or current.etag != if_match:
            raise StaleVersionError("the assessment changed", reason=DOCUMENT_MODIFIED)
        if current.assessment.status in _SEALED_STATUSES:
            before = current.assessment.model_dump(mode="json", exclude={"status", "updated_at"})
            after = assessment.model_dump(mode="json", exclude={"status", "updated_at"})
            moving = current.assessment.status == "approved" and assessment.status == "superseded"
            if not moving or before != after:
                raise StaleVersionError("an approved version is sealed", reason=SEALED)
            review_reason, decided_by = current.review_reason, current.decided_by
        body = self._document(assessment, review_reason, decided_by)
        return self._stored(await self._docs.replace(body, if_match=if_match))

    async def list(
        self,
        customer_id: str,
        domain_id: str,
        *,
        ai_system_id: str | None = None,
        assessment_id: str | None = None,
        status: str | None = None,
        limit: int = 50,
    ) -> list[StoredAssessment]:
        equals: dict[str, str | int] = {}
        if ai_system_id is not None:
            equals["ai_system_id"] = ai_system_id
        if assessment_id is not None:
            equals["assessment_id"] = assessment_id
        if status is not None:
            equals["status"] = status
        query = Query(
            doc_type=ASSESSMENT_DOC_TYPE,
            equals=equals,
            order_by="created_at",
            descending=True,
            limit=limit,
        )
        rows = await self._docs.query(customer_id, domain_id, query)
        stored = [self._stored(row) for row in rows]
        stored.sort(key=lambda s: (s.assessment.assessment_id.root, -s.assessment.version))
        return stored


@dataclass(frozen=True, slots=True)
class RiskStores:
    systems: AiSystemStore
    determinations: DeterminationStore
    assessments: ImpactAssessmentStore


def in_memory_risk_stores() -> RiskStores:
    """Three stores over three in-memory containers (``NS_ENV=local`` and tests)."""
    return RiskStores(
        systems=AiSystemStore(InMemoryRiskDocuments()),
        determinations=DeterminationStore(InMemoryRiskDocuments()),
        assessments=ImpactAssessmentStore(InMemoryRiskDocuments()),
    )


def risk_stores_over(documents: Sequence[RiskDocuments]) -> RiskStores:
    """Stores over ``(ai_systems, risk_determinations, impact_assessments)`` ports."""
    systems, determinations, assessments = documents
    return RiskStores(
        systems=AiSystemStore(systems),
        determinations=DeterminationStore(determinations),
        assessments=ImpactAssessmentStore(assessments),
    )
